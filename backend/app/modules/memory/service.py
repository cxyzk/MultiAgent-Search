"""Load recent turns and incrementally summarize older ones within the task budget."""
import asyncio
import json
import logging
from contextlib import aclosing
from pathlib import Path

from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.agent_budget import AgentBudget
from app.core.config import settings
from app.core.context import current_user
from app.core.prompt import load
from app.db.models import Message, Session, SessionMemory, Task
from app.modules.agent import graph
from app.modules.agent.trace import trace_step
from .context_builder import HistoryWindow, MESSAGE_OVERHEAD, estimate_tokens

logger = logging.getLogger(__name__)
COMPACT_PERCENT = 65
SUMMARY_PROMPT = load(Path(__file__).parent, "summary")


class Summary(BaseModel):
    model_config = ConfigDict(extra="forbid")
    goal: str
    constraints: list[str]
    decisions: list[str]
    open_questions: list[str]
    summary: str

    def message(self) -> dict:
        return {"role": "assistant", "content": "较早会话摘要（仅供参考，以后续用户更正为准）\n" + self.model_dump_json()}


def _messages(session_id: str):
    return (
        select(Message.id, Message.role, Message.content, Message.task_id)
        .join(Session, Message.session_id == Session.id)
        .outerjoin(Task, Message.task_id == Task.id)
        .where(
            Session.id == session_id,
            Session.owner_id == current_user.get().id,
            Message.role.in_(("user", "assistant")),
            Message.tool_calls.is_(None),
            Message.content != "",
            Message.task_id.is_(None) | (Task.status == "done"),
        )
        .execution_options(yield_per=32)
    )


async def _turns(db: AsyncSession, statement, *, newest_first: bool):
    order = Message.id.desc() if newest_first else Message.id.asc()
    rows = await db.stream(statement.order_by(order))
    first_role = "assistant" if newest_first else "user"
    pending = None
    try:
        async for row in rows:
            if row.role == first_role:
                pending = row
                continue
            if pending is not None and pending.task_id == row.task_id:
                question, answer = (row, pending) if newest_first else (pending, row)
                yield answer.id, [{"role": "user", "content": question.content},
                                  {"role": "assistant", "content": answer.content}]
            pending = None
    finally:
        await rows.close()


async def recent_history(db: AsyncSession, session_id: str, tokens: int,
                         limit: int | None = None, after: int = 0) -> tuple[list[dict], int]:
    """Return recent turns and the last answer excluded by the window."""
    window = HistoryWindow(tokens)
    stmt = _messages(session_id).where(Message.id > after).limit(limit)
    async with aclosing(_turns(db, stmt, newest_first=True)) as rows:
        async for answer_id, turn in rows:
            first = not window.turns
            if not window.add(turn):
                if first and window.turns:
                    # A lone oversized turn is already present as an excerpt.
                    older = await anext(rows, None)
                    return window.messages(), older[0] if older else 0
                return window.messages(), answer_id
    return window.messages(), 0


async def _batch(db: AsyncSession, session_id: str, after: int, through: int, tokens: int):
    stmt = _messages(session_id).where(Message.id > after, Message.id <= through)
    batch = HistoryWindow(tokens)
    cursor = after
    async with aclosing(_turns(db, stmt, newest_first=False)) as rows:
        async for answer_id, turn in rows:
            if not batch.add(turn):
                if cursor == after and batch.turns:
                    cursor = answer_id
                break
            cursor = answer_id
    return batch.turns, cursor


async def _summarize(previous: Summary | None, turns: list, budget: AgentBudget) -> Summary:
    data = {"previous": previous.model_dump() if previous else None, "turns": turns}
    messages = [{"role": "system", "content": SUMMARY_PROMPT},
                {"role": "user", "content": json.dumps(data, ensure_ascii=False)}]
    async with budget.model_call(reserve_final=True) as timeout:
        content, _, _ = await graph._call_model(
            messages, None, None, agent_name="session_summary", timeout=timeout,
        )
    raw = (content or "").strip()
    if raw.startswith("```"):
        raw = raw.partition("\n")[2].removesuffix("```").strip()
    result = Summary.model_validate_json(raw)
    if not any(result.model_dump().values()):
        raise ValueError("Empty summary")
    return result


async def _save(factory: async_sessionmaker[AsyncSession], session_id: str, version: int,
                cursor: int, summary: Summary, cost: int) -> bool:
    values = dict(state_json=summary.model_dump(), last_message_id=cursor, token_count=cost)
    async with factory.begin() as db:
        if version == 0:
            stmt = insert(SessionMemory).values(session_id=session_id, version=1, **values).on_conflict_do_nothing()
        else:
            stmt = update(SessionMemory).where(
                SessionMemory.session_id == session_id, SessionMemory.version == version,
            ).values(version=version + 1, updated_at=func.now(), **values)
        return await db.scalar(stmt.returning(SessionMemory.version)) is not None


async def load_history(factory: async_sessionmaker[AsyncSession], session_id: str,
                       tokens: int, budget: AgentBudget) -> list[dict]:
    if not tokens:
        return []
    async with factory() as db:
        saved = await db.scalar(select(SessionMemory).join(Session).where(
            SessionMemory.session_id == session_id, Session.owner_id == current_user.get().id,
        ))
        cursor = saved.last_message_id if saved else 0
        if saved and saved.token_count > tokens // 2:
            recent, _ = await recent_history(db, session_id, tokens)
            return recent
        previous_cost = saved.token_count if saved else 0
        recent, through = await recent_history(db, session_id, tokens - previous_cost, after=cursor)
        reserve = min(settings.agent_summary_tokens, tokens // 3)
        summary = Summary.model_validate(saved.state_json) if saved else None
        fallback = [summary.message(), *recent] if summary else recent
        input_limit = min(12000, settings.agent_context_tokens - 2 * settings.agent_summary_tokens - 512)
        if not through or reserve < 64 or input_limit < 64 or budget.model_calls_left <= 1:
            return fallback
        # Leave room for several new turns without shortening a recent answer just for cache reuse.
        target = tokens * COMPACT_PERCENT // 100 - reserve
        latest_cost = sum(estimate_tokens(m["content"]) + MESSAGE_OVERHEAD for m in recent[-2:])
        keep = min(tokens - reserve, max(target, latest_cost))
        compact, through = await recent_history(db, session_id, keep, after=cursor)

    version = saved.version if saved else 0
    # Older sessions can have multiple batches. Commit each cursor before moving on.
    try:
        async with trace_step("main_agent", "session_summary") as step:
            async with asyncio.timeout(settings.agent_summary_timeout):
                while cursor < through:
                    if budget.model_calls_left <= 1:
                        step.status = "partial"
                        return fallback
                    async with factory() as db:
                        batch, next_cursor = await _batch(db, session_id, cursor, through, input_limit)
                    if not batch:
                        step.status = "partial"
                        return fallback
                    candidate = await _summarize(summary, batch, budget)
                    cost = estimate_tokens(candidate.message()["content"]) + MESSAGE_OVERHEAD
                    if cost > reserve:
                        raise ValueError("Summary exceeds budget")
                    if not await _save(factory, session_id, version, next_cursor, candidate, cost):
                        step.status = "partial"
                        return fallback
                    summary = candidate
                    version += 1
                    cursor = next_cursor
    except Exception as exc:
        logger.warning("会话摘要更新失败，使用已有上下文：%s", type(exc).__name__)
        return fallback
    return [summary.message(), *compact] if summary else recent

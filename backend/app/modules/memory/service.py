"""Load recent turns and incrementally summarize older ones within the task budget."""
import asyncio
import json
import logging
from contextlib import aclosing
from pathlib import Path

from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.agent_budget import AgentBudget
from app.core.config import settings
from app.core.context import current_user
from app.core.prompt import load
from app.modules.agent import graph
from app.modules.agent.tool_markup import clean_tool_text
from app.modules.agent.trace import trace_step
from .repositories.history import HistoryRepository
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


async def _turns(db: AsyncSession, session_id: str, *, newest_first: bool, after: int,
                 through: int | None = None, limit: int | None = None):
    repo = HistoryRepository(db, current_user.get().id)
    first_role = "assistant" if newest_first else "user"
    pending = None
    async with repo.stream_messages(
        session_id, newest_first=newest_first, after=after, through=through, limit=limit,
    ) as rows:
        async for row in rows:
            if row.role == first_role:
                pending = row
                continue
            if pending is not None and pending.task_id == row.task_id:
                question, answer = (row, pending) if newest_first else (pending, row)
                # 旧回答中的工具标记不能作为后续模型的对话示例。
                content = clean_tool_text(answer.content)
                if content.strip():
                    if answer.web_result is True:
                        content = "【该轮已联网取得资料，未必能证实结论】\n" + content
                    elif answer.web_result is False:
                        content = "【该轮尝试联网，未记录到成功结果】\n" + content
                    yield answer.id, [{"role": "user", "content": question.content},
                                      {"role": "assistant", "content": content}]
            pending = None


async def recent_history(db: AsyncSession, session_id: str, tokens: int,
                         limit: int | None = None, after: int = 0) -> tuple[list[dict], int]:
    """Return recent turns and the last answer excluded by the window."""
    window = HistoryWindow(tokens)
    async with aclosing(_turns(db, session_id, newest_first=True, after=after, limit=limit)) as rows:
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
    batch = HistoryWindow(tokens)
    cursor = after
    async with aclosing(_turns(db, session_id, newest_first=False, after=after, through=through)) as rows:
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
    async with factory.begin() as db:
        repo = HistoryRepository(db, current_user.get().id)
        return await repo.save_summary(session_id, version, cursor, summary.model_dump(), cost)


async def load_history(factory: async_sessionmaker[AsyncSession], session_id: str,
                       tokens: int, budget: AgentBudget) -> list[dict]:
    if not tokens:
        return []
    async with factory() as db:
        saved = await HistoryRepository(db, current_user.get().id).get_summary(session_id)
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

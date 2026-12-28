"""Carry a short digest of the previous conversation into a young chat."""
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.context import current_task, current_user, memory_refs
from app.modules.agent.utils.tool_markup import clean_tool_text
from ..utils.context import MESSAGE_OVERHEAD, estimate_tokens
from ..repositories.history import HistoryRepository
from ..repositories.personal import PersonalMemoryRepository
from ..schemas import Summary
from .personal import PersonalMemoryService
from .history import recent_history

Factory = async_sessionmaker[AsyncSession]
YOUNG_TURNS = 4
DIGEST_TOKENS = 500
HEADER = "上次会话（仅供参考，当前问题优先。结论未经本轮核实）"


def _when(moment: datetime) -> str:
    zone = (current_task.get() or {}).get("timezone")
    local = moment.astimezone(ZoneInfo(zone) if zone else None)
    return f"{local:%Y-%m-%d %H:%M}"


def _clip(text: str, limit: int) -> str:
    text = clean_tool_text(text).strip()
    if len(text) <= limit:
        return text
    return text[: limit * 3 // 4] + "…" + text[-(limit // 4) :]


def _lines(title: str, when: str, summary: Summary | None, turns: list[dict]) -> str:
    lines = [HEADER, f"标题：{title or '未命名会话'}", f"时间：{when}"]
    if summary:
        if summary.goal:
            lines.append(f"主题：{summary.goal}")
        if summary.decisions:
            lines.append("已确认：" + "；".join(summary.decisions[:4]))
        if summary.open_questions:
            lines.append("未完成：" + "；".join(summary.open_questions[:4]))
        if summary.summary:
            lines.append("背景：" + _clip(summary.summary, 180))
    question = next((m["content"] for m in reversed(turns) if m["role"] == "user"), "")
    answer = next((m["content"] for m in reversed(turns) if m["role"] == "assistant"), "")
    if question:
        lines.append("最近提问：" + _clip(question, 160))
    if answer and not answer.startswith("较早会话摘要"):
        lines.append("最近回答：" + _clip(answer, 280))
    return "\n".join(lines)


async def last_session_context(factory: Factory, tokens: int) -> tuple[list[dict], int]:
    """Inject the latest other finished chat while the current one is still short."""
    session_id = (current_task.get() or {}).get("session_id")
    available = min(tokens // 4, DIGEST_TOKENS)
    if not session_id or available <= estimate_tokens(HEADER) + MESSAGE_OVERHEAD:
        return [], tokens
    async with factory() as db:
        owner_id = current_user.get().id
        if not await PersonalMemoryService(PersonalMemoryRepository(db, owner_id)).enabled():
            return [], tokens
        repo = HistoryRepository(db, owner_id)
        if await repo.answer_count(session_id) >= YOUNG_TURNS:
            return [], tokens
        previous = await repo.previous_session(session_id)
        if previous is None:
            return [], tokens
        saved = await repo.get_summary(previous.id)
        summary = Summary.model_validate(saved.state_json) if saved else None
        turns, _ = await recent_history(db, previous.id, min(available, 360))
        content = _lines(previous.title, _when(previous.updated_at), summary, turns)
        cost = estimate_tokens(content) + MESSAGE_OVERHEAD
        if cost > available:
            content = _clip(content, max(80, available * 3 - 24))
            cost = estimate_tokens(content) + MESSAGE_OVERHEAD
        if cost > available or content.strip() == HEADER:
            return [], tokens
        refs = memory_refs.get()
        if refs is not None:
            refs.append(dict(kind="上次会话", name=previous.title or previous.id,
                             value=content, date=previous.updated_at.isoformat(),
                             session_id=previous.id))
    return [{"role": "assistant", "content": content}], tokens - cost

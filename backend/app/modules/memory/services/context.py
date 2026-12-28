"""Account memory stored as one document and rewritten by the main agent."""
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.context import current_user
from ..repositories.personal import PersonalMemoryRepository
from ..utils.context import HistoryLoader, MESSAGE_OVERHEAD, estimate_tokens, fit_history
from .personal import PersonalMemoryService
from .previous import last_session_context

Factory = async_sessionmaker[AsyncSession]


async def personal_context(factory: Factory, tokens: int) -> tuple[list[dict], int]:
    """Give the agent the current memory document and leave room for session history."""
    header = "账号记忆（仅作背景，以当前要求为准。修改时提交完整全文）"
    if tokens <= estimate_tokens(header) + MESSAGE_OVERHEAD:
        return [], tokens
    async with factory() as db:
        service = PersonalMemoryService(PersonalMemoryRepository(db, current_user.get().id))
        text = await service.context_entries()
        if text is None:
            return [], tokens
    if not text:
        return [], tokens
    content = header + "\n" + text
    used = estimate_tokens(content) + MESSAGE_OVERHEAD
    return [{"role": "assistant", "content": content}], max(0, tokens - used)


def _with_previous(messages: list[dict], previous: list[dict]) -> list[dict]:
    if not previous:
        return messages
    index = 0
    while index < len(messages) and messages[index]["role"] == "assistant" and (
        messages[index]["content"].startswith("账号记忆")
    ):
        index += 1
    return [*messages[:index], *previous, *messages[index:]]


def with_personal_memory(factory: Factory, history: HistoryLoader | list[dict] | None) -> HistoryLoader:
    async def load(tokens, budget):
        personal, after_personal = await personal_context(factory, tokens)
        previous, remaining = await last_session_context(factory, after_personal)
        recent = await history(remaining, budget) if callable(history) else fit_history(history or [], remaining)
        return _with_previous(personal + recent, previous)

    return load

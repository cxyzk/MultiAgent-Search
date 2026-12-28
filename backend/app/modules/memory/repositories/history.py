from contextlib import asynccontextmanager

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Message, Session, SessionMemory, Task, TaskTraceEvent


class HistoryRepository:
    def __init__(self, db: AsyncSession, owner_id: int):
        self.db = db
        self.owner_id = owner_id

    @asynccontextmanager
    async def stream_messages(self, session_id: str, *, newest_first: bool, after: int,
                              through: int | None = None, limit: int | None = None):
        # 按原任务的执行记录区分有返回、尝试未成功、无记录。历史证据回查不算本轮联网。
        web_result = (
            select(func.bool_or(TaskTraceEvent.status == "done"))
            .where(TaskTraceEvent.task_id == Message.task_id, Message.role == "assistant",
                   TaskTraceEvent.step.in_(("tavily_search", "fetch_url", "search", "supplement")))
            .scalar_subquery()
        )
        stmt = (
            select(Message.id, Message.role, Message.content, Message.task_id,
                   web_result.label("web_result"))
            .join(Session, Message.session_id == Session.id)
            .outerjoin(Task, Message.task_id == Task.id)
            .where(
                Session.id == session_id,
                Session.owner_id == self.owner_id,
                Message.role.in_(("user", "assistant")),
                Message.tool_calls.is_(None),
                Message.content != "",
                Message.task_id.is_(None) | (Task.status == "done"),
            )
            .execution_options(yield_per=32)
        )
        stmt = stmt.where(Message.id > after)
        if through is not None:
            stmt = stmt.where(Message.id <= through)
        order = Message.id.desc() if newest_first else Message.id.asc()
        rows = await self.db.stream(stmt.order_by(order).limit(limit))
        try:
            yield rows
        finally:
            await rows.close()

    def _completed_answers(self, session_id: str | None = None):
        stmt = (
            select(Message.session_id)
            .join(Session, Message.session_id == Session.id)
            .outerjoin(Task, Message.task_id == Task.id)
            .where(
                Session.owner_id == self.owner_id,
                Message.role == "assistant",
                Message.tool_calls.is_(None),
                Message.content != "",
                Message.task_id.is_(None) | (Task.status == "done"),
            )
        )
        if session_id is not None:
            stmt = stmt.where(Message.session_id == session_id)
        return stmt

    async def answer_count(self, session_id: str) -> int:
        stmt = select(func.count()).select_from(self._completed_answers(session_id).subquery())
        return await self.db.scalar(stmt) or 0

    async def previous_session(self, current_id: str):
        """Latest other session that already has a completed answer."""
        stmt = (
            select(Session.id, Session.title, Session.updated_at)
            .where(
                Session.owner_id == self.owner_id,
                Session.id != current_id,
                Session.id.in_(self._completed_answers()),
            )
            .order_by(Session.updated_at.desc(), Session.id.desc())
            .limit(1)
        )
        return (await self.db.execute(stmt)).first()

    async def get_summary(self, session_id: str) -> SessionMemory | None:
        return await self.db.scalar(select(SessionMemory).join(Session).where(
            SessionMemory.session_id == session_id, Session.owner_id == self.owner_id,
        ))

    async def save_summary(self, session_id: str, version: int, cursor: int,
                           state: dict, cost: int) -> bool:
        values = dict(state_json=state, last_message_id=cursor, token_count=cost)
        if version == 0:
            stmt = insert(SessionMemory).values(session_id=session_id, version=1, **values).on_conflict_do_nothing()
        else:
            stmt = update(SessionMemory).where(
                SessionMemory.session_id == session_id, SessionMemory.version == version,
            ).values(version=version + 1, updated_at=func.now(), **values)
        return await self.db.scalar(stmt.returning(SessionMemory.version)) is not None

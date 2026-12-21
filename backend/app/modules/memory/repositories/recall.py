from contextlib import asynccontextmanager

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.db.models import Message, Session, Task


class RecallRepository:
    def __init__(self, db: AsyncSession, owner_id: int):
        self.db = db
        self.owner_id = owner_id

    async def completed_research(self, active: str, task_id: str, *, limit: int):
        answer_id = (select(func.max(Message.id)).where(
            Message.task_id == Task.id, Message.session_id == Task.session_id,
            Message.role == "assistant", Message.tool_calls.is_(None), Message.content != "",
        ).correlate(Task).scalar_subquery())
        stmt = (select(Task.id, Task.session_id, Task.created_at, Task.query,
                       Message.id.label("answer_id"), Message.content, Message.reference_urls)
                .select_from(Task).join(Session, Session.id == Task.session_id)
                .join(Message, Message.id == answer_id)
                .where(Session.owner_id == self.owner_id, Session.id != active, Task.status == "done")
                .order_by(Task.created_at.desc(), Message.id.desc()))
        memory_call = select(Message.id).where(
            Message.task_id == Task.id, Message.tool_calls.contains([{"function": {"name": "manage_memory"}}])
        ).correlate(Task).exists()
        stmt = stmt.where(~memory_call)
        if task_id:
            stmt = stmt.where(Task.id == task_id)
        return (await self.db.execute(stmt.limit(limit))).all()

    async def evidence_before(self, session_id: str, task_id: str, answer_id: int) -> list[Message]:
        stmt = (select(Message)
                .options(load_only(Message.role, Message.content, Message.tool_calls, Message.tool_call_id))
                .where(Message.session_id == session_id, Message.task_id == task_id,
                       Message.id < answer_id, Message.role.in_(("tool", "assistant")))
                .order_by(Message.id))
        stmt = stmt.join(Session, Session.id == Message.session_id).where(Session.owner_id == self.owner_id)
        return list(await self.db.scalars(stmt))

    @asynccontextmanager
    async def stream_evidence(self, session_id: str):
        stmt = (
            select(Message)
            .options(load_only(Message.task_id, Message.role, Message.content, Message.tool_calls,
                               Message.tool_call_id, Message.reference_urls))
            .join(Task, Task.id == Message.task_id)
            .join(Session, Session.id == Task.session_id)
            .where(Session.owner_id == self.owner_id, Session.id == session_id,
                   Message.session_id == session_id, Task.status == "done",
                   Message.role.in_(("assistant", "tool")))
            .order_by(Task.created_at.desc(), Task.id, Message.id)
            .execution_options(yield_per=32)
        )
        rows = await self.db.stream_scalars(stmt)
        try:
            yield rows
        finally:
            await rows.close()

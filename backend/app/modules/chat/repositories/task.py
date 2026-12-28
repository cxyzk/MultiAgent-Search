from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Session, Task, TaskTraceEvent


class TaskRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def trace(self, session_id: str, task_id: str, owner_id: int):
        stmt = (
            select(Task.status, TaskTraceEvent)
            .join(Session, Session.id == Task.session_id)
            .outerjoin(TaskTraceEvent, TaskTraceEvent.task_id == Task.id)
            .where(Session.owner_id == owner_id, Task.session_id == session_id, Task.id == task_id)
            .order_by(TaskTraceEvent.seq)
        )
        return (await self.db.execute(stmt)).all()

    def add_trace(self, task_id: str, seq: int, payload: dict) -> None:
        self.db.add(TaskTraceEvent.from_event(task_id, seq, payload))

    async def create(self, task_id: str, session_id: str, query: str, *,
                     deep_think: bool = False) -> None:
        self.db.add(Task(id=task_id, session_id=session_id, status="running", query=query,
                         deep_think=deep_think))
        await self.db.flush()

    async def finish(self, task_id: str, status: str, error: str | None = None,
                     *, interrupt_reason: str | None = None) -> None:
        if status == "interrupted" and interrupt_reason is None:
            interrupt_reason = "cancelled"
        await self.db.execute(
            update(Task).where(Task.id == task_id)
            .values(status=status, error=error, interrupt_reason=interrupt_reason, finished_at=datetime.now(UTC))
        )

    async def interrupt_running(self) -> None:
        await self.db.execute(
            update(Task).where(Task.status == "running").values(
                status="interrupted", interrupt_reason="restart", finished_at=func.now(),
            )
        )

    async def status(self, session_id: str, task_id: str, owner_id: int) -> str | None:
        stmt = select(Task.status).join(Session, Session.id == Task.session_id).where(
            Task.id == task_id, Task.session_id == session_id, Session.owner_id == owner_id,
        )
        return await self.db.scalar(stmt)

    async def list_recent(self, session_id: str, owner_id: int, limit: int):
        stmt = (
            select(Task.id, Task.status, Task.query, Task.error, Task.created_at, Task.finished_at,
                   Task.deep_think, Task.interrupt_reason)
            .join(Session, Session.id == Task.session_id)
            .where(Session.owner_id == owner_id, Task.session_id == session_id)
            .order_by(Task.created_at.desc())
            .limit(limit)
        )
        return (await self.db.execute(stmt)).mappings().all()

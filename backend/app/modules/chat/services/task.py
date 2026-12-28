from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import current_user
from app.db.session import transaction
from ..repositories.task import TaskRepository


class TaskService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.tasks = TaskRepository(db)

    async def get_trace(self, session_id: str, task_id: str) -> dict | None:
        rows = await self.tasks.trace(session_id, task_id, current_user.get().id)
        if not rows:
            return None
        return {
            "status": rows[0].status,
            "events": [event.as_event() for _, event in rows if event is not None],
        }

    async def create_task(self, task_id: str, session_id: str, query: str) -> None:
        async with transaction(self.db):
            await self.tasks.create(task_id, session_id, query)

    async def finish_task(self, task_id: str, status: str, error: str | None = None) -> None:
        async with transaction(self.db):
            await self.tasks.finish(task_id, status, error)

    async def interrupt_running(self) -> None:
        async with transaction(self.db):
            await self.tasks.interrupt_running()

    async def status(self, session_id: str, task_id: str) -> str | None:
        return await self.tasks.status(session_id, task_id, current_user.get().id)

    async def list_tasks(self, session_id: str, limit: int = 20) -> list[dict]:
        rows = await self.tasks.list_recent(session_id, current_user.get().id, limit)
        return [dict(row) for row in rows]

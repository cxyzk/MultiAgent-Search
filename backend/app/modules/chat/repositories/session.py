from datetime import UTC, datetime

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Session


class SessionRepository:
    def __init__(self, db: AsyncSession, owner_id: int):
        self.db = db
        self.owner_id = owner_id

    def _owned(self, session_id: str):
        return (Session.id == session_id) & (Session.owner_id == self.owner_id)

    async def exists(self, session_id: str, *, lock: bool = False) -> bool:
        stmt = select(Session.id).where(self._owned(session_id))
        if lock:
            stmt = stmt.with_for_update()
        return await self.db.scalar(stmt) is not None

    async def create(self, session_id: str, title: str) -> None:
        self.db.add(Session(owner_id=self.owner_id, id=session_id, title=title))
        await self.db.flush()

    async def ensure(self, session_id: str, title: str) -> None:
        await self.db.execute(
            insert(Session).values(owner_id=self.owner_id, id=session_id, title=title)
            .on_conflict_do_nothing(index_elements=[Session.id])
        )

    async def touch(self, session_id: str) -> bool:
        stmt = (update(Session).where(self._owned(session_id))
                .values(updated_at=datetime.now(UTC)).returning(Session.id))
        return await self.db.scalar(stmt) is not None

    async def list_recent(self):
        stmt = (select(Session.id, Session.title, Session.updated_at)
                .where(Session.owner_id == self.owner_id).order_by(Session.updated_at.desc()))
        return (await self.db.execute(stmt)).mappings().all()

    async def delete(self, session_id: str) -> None:
        await self.db.execute(delete(Session).where(self._owned(session_id)))

    async def rename(self, session_id: str, title: str) -> str | None:
        return await self.db.scalar(
            update(Session).where(self._owned(session_id)).values(title=title).returning(Session.title)
        )

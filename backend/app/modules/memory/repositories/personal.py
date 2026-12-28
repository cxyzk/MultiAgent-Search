from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import User, UserMemory


class PersonalMemoryRepository:
    """所有操作限定在同一个账号，编辑和删除可附带乐观锁版本。"""

    def __init__(self, db: AsyncSession, owner_id: int):
        self.db = db
        self.owner_id = owner_id

    async def enabled(self, *, lock: bool = False) -> bool:
        stmt = select(User.memory_enabled).where(User.id == self.owner_id)
        return await self.db.scalar(stmt.with_for_update() if lock else stmt)

    async def configure(self, enabled: bool) -> None:
        await self.db.execute(update(User).where(User.id == self.owner_id).values(memory_enabled=enabled))

    async def entries(self, *, limit: int | None = None, lock: bool = False) -> Sequence[UserMemory]:
        stmt = (
            select(UserMemory).filter_by(owner_id=self.owner_id)
            .order_by(UserMemory.updated_at.desc(), UserMemory.kind, UserMemory.name).limit(limit)
        )
        return (await self.db.scalars(stmt.with_for_update() if lock else stmt)).all()

    async def add(self, kind: str, name: str, value: str) -> bool:
        stmt = insert(UserMemory).values(
            owner_id=self.owner_id, kind=kind, name=name, value=value,
        ).on_conflict_do_nothing()
        return await self.db.scalar(stmt.returning(UserMemory.name)) is not None

    async def edit(self, kind: str, name: str, value: str, *,
                   updated_at: datetime | None = None) -> UserMemory | None:
        stmt = update(UserMemory).filter_by(owner_id=self.owner_id, kind=kind, name=name)
        if updated_at is not None:
            stmt = stmt.where(UserMemory.updated_at == updated_at)
        stmt = stmt.values(value=value, updated_at=func.now()).returning(UserMemory)
        return await self.db.scalar(stmt)

    async def remove(self, kind: str, name: str, *, updated_at: datetime | None = None) -> bool:
        stmt = delete(UserMemory).filter_by(owner_id=self.owner_id, kind=kind, name=name)
        if updated_at is not None:
            stmt = stmt.where(UserMemory.updated_at == updated_at)
        return await self.db.scalar(stmt.returning(UserMemory.name)) is not None

    async def replace_all(self, entries: list[tuple[str, str, str]]) -> None:
        await self.db.execute(delete(UserMemory).filter_by(owner_id=self.owner_id))
        self.db.add_all(UserMemory(owner_id=self.owner_id, kind=kind, name=name, value=value)
                        for kind, name, value in entries)
        await self.db.flush()

    async def save(self, text: str) -> None:
        await self.replace_all([("事实", "摘要", text)] if text else [])

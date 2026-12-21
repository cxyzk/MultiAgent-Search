from datetime import datetime

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuthSession, User


class AuthRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def by_email(self, email: str) -> User | None:
        return await self.db.scalar(select(User).where(User.email == email))

    async def active_user(self, user_id: int, token_hash: str, at: datetime) -> User | None:
        return await self.db.scalar(select(User).join(AuthSession).where(
            AuthSession.token_hash == token_hash, User.id == user_id,
            AuthSession.expires_at > at, User.is_active,
        ))

    async def update_password_hash(self, user: User, replacement: str) -> None:
        await self.db.execute(
            update(User).where(User.id == user.id, User.password_hash == user.password_hash)
            .values(password_hash=replacement)
        )

    async def replace_session(self, user_id: int, token_hash: str, previous_hash: str | None,
                              at: datetime, expires_at: datetime) -> None:
        expired = AuthSession.expires_at <= at
        if previous_hash:
            expired = expired | (AuthSession.token_hash == previous_hash)
        await self.db.execute(delete(AuthSession).where(expired))
        self.db.add(AuthSession(token_hash=token_hash, user_id=user_id, expires_at=expires_at))

    async def revoke(self, token_hash: str) -> None:
        await self.db.execute(delete(AuthSession).where(AuthSession.token_hash == token_hash))

    async def lock_admin(self) -> User | None:
        return await self.db.scalar(select(User).where(User.role == "admin").with_for_update())

    def save_account(self, admin: User | None, *, email: str, name: str, password_hash: str) -> None:
        user = admin if admin is not None else User(role="user")
        user.email = email
        user.display_name = name
        user.password_hash = password_hash
        user.is_active = True
        self.db.add(user)

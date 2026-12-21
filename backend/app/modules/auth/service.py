"""认证业务。密码校验在两个短数据库会话之间执行。"""
import asyncio
from collections import defaultdict, deque
from secrets import token_urlsafe
from time import monotonic

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import User
from .passwords import hasher, verify_password
from .repository import AuthRepository
from .tokens import TTL, digest, now

dummy_hash = hasher.hash(token_urlsafe())
attempts = defaultdict(deque)
slots = asyncio.Semaphore(2)


class InvalidCredentials(Exception):
    pass


class TooManyAttempts(Exception):
    pass


class AccountCreationError(Exception):
    pass


class AuthService:
    def __init__(self, factory: async_sessionmaker[AsyncSession]):
        self.factory = factory

    async def lookup(self, claims: dict | None) -> User | None:
        if not claims or claims["exp"] <= now().timestamp():
            return None
        async with self.factory() as db:
            return await AuthRepository(db).active_user(int(claims["sub"]), digest(claims["sid"]), now())

    async def login(self, email: str, password: str, host: str, previous: dict | None) -> tuple[User, str]:
        recent = attempts[host]
        while recent and recent[0] < monotonic() - 60:
            recent.popleft()
        if len(recent) >= 10:
            raise TooManyAttempts("尝试次数过多，请稍后再试")
        recent.append(monotonic())
        async with self.factory() as db:
            user = await AuthRepository(db).by_email(email)
        replacement = None
        async with slots:
            valid = await asyncio.to_thread(verify_password, (user and user.password_hash) or dummy_hash, password)
            if not valid or not user or not user.is_active or not user.password_hash:
                raise InvalidCredentials("邮箱或密码错误")
            if hasher.check_needs_rehash(user.password_hash):
                replacement = await asyncio.to_thread(hasher.hash, password)
        recent.clear()
        raw = token_urlsafe(32)
        async with self.factory.begin() as db:
            repo = AuthRepository(db)
            if replacement:
                await repo.update_password_hash(user, replacement)
            at = now()
            await repo.replace_session(user.id, digest(raw), digest(previous["sid"]) if previous else None,
                                       at, at + TTL)
        return user, raw

    async def logout(self, claims: dict | None) -> None:
        if claims:
            async with self.factory.begin() as db:
                await AuthRepository(db).revoke(digest(claims["sid"]))

    async def create_account(self, role: str, email: str, name: str, password: str) -> None:
        password_hash = await asyncio.to_thread(hasher.hash, password)
        async with self.factory.begin() as db:
            repo = AuthRepository(db)
            if await repo.by_email(email):
                raise AccountCreationError("邮箱已存在")
            admin = None
            if role == "admin":
                admin = await repo.lock_admin()
                if not admin or admin.password_hash:
                    raise AccountCreationError("管理员已设置或缺少迁移")
            repo.save_account(admin, email=email, name=name[:64], password_hash=password_hash)

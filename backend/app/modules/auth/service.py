"""认证业务。密码校验在两个短数据库会话之间执行。"""
import asyncio
from collections import defaultdict, deque
from hashlib import sha256
from hmac import compare_digest
import secrets
from secrets import token_urlsafe
from time import monotonic

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import User
from .utils import captcha
from .utils.passwords import hasher, verify_password
from .repositories.auth import AuthRepository
from .repositories.captcha import TTL_SECONDS as CAPTCHA_TTL, captcha_repository
from .utils.tokens import TTL, digest, now

dummy_hash = hasher.hash(token_urlsafe())
attempts = defaultdict(deque)
slots = asyncio.Semaphore(2)
render_slots = asyncio.Semaphore(2)
CAPTCHA_ALPHABET = "34679ACDEFHJKMNPRTUWXY"


def captcha_hash(captcha_id: str, code: str) -> str:
    return sha256(f"{captcha_id}:{code.strip().upper()}".encode()).hexdigest()


class InvalidCaptcha(Exception):
    pass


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

    async def add_user(self, email: str, name: str, password: str) -> User:
        async with self.factory() as db:
            if await AuthRepository(db).by_email(email):
                raise AccountCreationError("邮箱已存在")
        async with slots:
            password_hash = await asyncio.to_thread(hasher.hash, password)
        try:
            async with self.factory.begin() as db:
                user = await AuthRepository(db).add_user(
                    email, name or email.split("@")[0][:64], password_hash)
        except IntegrityError as exc:
            async with self.factory() as db:
                if await AuthRepository(db).by_email(email):
                    raise AccountCreationError("邮箱已存在") from exc
            raise
        return user

    async def list_users(self, offset: int, limit: int) -> tuple[list[User], int]:
        async with self.factory() as db:
            return await AuthRepository(db).list_users(offset, limit)

    @staticmethod
    def _limit(kind: str, host: str, maximum: int) -> None:
        if not captcha_repository.record_request(kind, host, maximum):
            raise TooManyAttempts("请求过于频繁，请稍后再试")

    async def create_captcha(self, host: str, previous: str | None = None,
                             theme: str = "light") -> tuple[str, str, int]:
        self._limit("captcha", host, 60)
        async with render_slots:
            captcha_id = secrets.token_urlsafe(32)
            code = "".join(secrets.choice(CAPTCHA_ALPHABET) for _ in range(5))
            if not captcha_repository.save(captcha_id, captcha_hash(captcha_id, code), previous):
                raise TooManyAttempts("请求过于频繁，请稍后再试")
            image = await asyncio.to_thread(captcha.render, code, theme)
        return captcha_id, image, CAPTCHA_TTL

    async def register(self, email: str, name: str, password: str,
                       captcha_id: str, captcha_code: str, host: str) -> User:
        self._limit("register", host, 20)
        expected = captcha_repository.pop(captcha_id)
        if expected is None or not compare_digest(expected, captcha_hash(captcha_id, captcha_code)):
            raise InvalidCaptcha("验证码错误或已过期，请重新输入")
        return await self.add_user(email, name, password)

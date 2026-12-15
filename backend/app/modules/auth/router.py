"""Same-origin browser sessions. Only token hashes are persisted."""
import asyncio
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from secrets import token_urlsafe
from time import monotonic

import jwt
from .passwords import hasher, verify_password
from app.core.config import settings
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import delete, select

from app.core.context import current_user
from app.db.models import AuthSession, Session, User
from app.db.session import SessionLocal

router = APIRouter()
COOKIE = "mas_access"
REFRESH = "mas_refresh"
ACCESS_TTL = timedelta(minutes=30)
TTL = timedelta(days=7)
dummy_hash = hasher.hash(token_urlsafe())
attempts = defaultdict(deque)
slots = asyncio.Semaphore(2)


def now():
    return datetime.now(UTC).replace(tzinfo=None)


def digest(token: str):
    return sha256(token.encode()).hexdigest()


def issue(uid: int, sid: str, kind: str, lifetime: timedelta) -> str:
    issued = datetime.now(UTC)
    claims = dict(sub=str(uid), sid=sid, kind=kind, iat=issued, exp=issued+lifetime,
                  iss="multiagent-search", aud="web")
    return jwt.encode(claims, settings.jwt_secret.get_secret_value(), algorithm="HS256")


def read_token(request: Request, kind="access"):
    raw = request.cookies.get(COOKIE if kind == "access" else REFRESH, "")
    try:
        claims = jwt.decode(raw, settings.jwt_secret.get_secret_value(), algorithms=["HS256"],
                            issuer="multiagent-search", audience="web",
                            options={"require": ["sub", "sid", "kind", "iat", "exp"]})
    except jwt.InvalidTokenError:
        return None
    sub = claims["sub"]
    if not sub.isascii() or not sub.isdecimal() or len(sub) > 19 or int(sub) >= 2**63:
        return None
    return claims if claims["kind"] == kind else None


def set_token(request, response, uid, sid, kind):
    access = kind == "access"
    ttl = ACCESS_TTL if access else TTL
    response.set_cookie(COOKIE if access else REFRESH, issue(uid, sid, kind, ttl),
                        path="/api" if access else "/api/auth", httponly=True,
                        secure=request.url.scheme == "https", samesite="lax",
                        max_age=int(ttl.total_seconds()))
    response.headers["Cache-Control"] = "no-store"


async def check_write(request: Request):
    # 自定义请求头要求浏览器跨源请求先预检，应用仅允许同源调用。
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        if request.headers.get("X-Requested-With") != "MultiAgent-Search":
            raise HTTPException(403, "请求来源无效")


async def lookup(claims):
    if not claims or claims["exp"] <= datetime.now(UTC).timestamp():
        return None
    async with SessionLocal() as db:
        return await db.scalar(select(User).join(AuthSession).where(
            AuthSession.token_hash == digest(claims["sid"]), User.id == int(claims["sub"]),
            AuthSession.expires_at > now(), User.is_active))


async def require_user(request: Request):
    user = await lookup(read_token(request))
    if not user:
        raise HTTPException(401, "请重新登录")
    token = current_user.set(user)
    try:
        yield user
    finally:
        current_user.reset(token)


async def require_admin(user: User = Depends(require_user)):
    if user.role != "admin":
        raise HTTPException(403, "仅管理员可操作")


async def check_session(request: Request, user: User = Depends(require_user)):
    sid = request.path_params.get("session_id")
    if sid:
        async with SessionLocal() as db:
            if not await db.scalar(select(Session.id).where(
                    Session.id == sid, Session.owner_id == user.id)):
                raise HTTPException(404, "会话不存在")


class Credentials(BaseModel):
    email: str = Field(min_length=1, max_length=254)
    password: SecretStr = Field(min_length=1, max_length=256)


def profile(user):
    return dict(id=str(user.id), email=user.email, display_name=user.display_name, role=user.role)


@router.get("/me")
async def me(response: Response, user: User = Depends(require_user)):
    response.headers["Cache-Control"] = "no-store"
    return profile(user)


@router.post("/login")
async def login(body: Credentials, request: Request, response: Response):
    host = request.client.host if request.client else "local"
    recent = attempts[host]
    while recent and recent[0] < monotonic() - 60:
        recent.popleft()
    if len(recent) >= 10:
        raise HTTPException(429, "尝试次数过多，请稍后再试")
    recent.append(monotonic())
    async with SessionLocal() as db:
        user = await db.scalar(select(User).where(User.email == body.email.strip().lower()))
    password = body.password.get_secret_value()
    replacement = None
    async with slots:
        valid = await asyncio.to_thread(verify_password, (user and user.password_hash) or dummy_hash, password)
        if not valid or not user or not user.is_active or not user.password_hash:
            raise HTTPException(401, "邮箱或密码错误")
        if hasher.check_needs_rehash(user.password_hash):
            replacement = await asyncio.to_thread(hasher.hash, password)
    recent.clear()
    raw = token_urlsafe(32)
    previous = read_token(request, "refresh") or read_token(request)
    async with SessionLocal.begin() as db:
        if replacement:
            from sqlalchemy import update
            await db.execute(update(User).where(User.id == user.id, User.password_hash == user.password_hash)
                             .values(password_hash=replacement))
        await db.execute(delete(AuthSession).where(
            (AuthSession.token_hash == (digest(previous["sid"]) if previous else "")) |
            (AuthSession.expires_at <= now())))
        db.add(AuthSession(token_hash=digest(raw), user_id=user.id, expires_at=now()+TTL))
    set_token(request, response, user.id, raw, "access")
    set_token(request, response, user.id, raw, "refresh")
    return profile(user)


@router.post("/refresh")
async def refresh(request: Request, response: Response):
    claims = read_token(request, "refresh")
    user = await lookup(claims)
    if not user:
        raise HTTPException(401, "请重新登录")
    set_token(request, response, user.id, claims["sid"], "access")
    return profile(user)


@router.post("/logout")
async def logout(request: Request, response: Response):
    claims = read_token(request, "refresh") or read_token(request)
    if claims:
        async with SessionLocal.begin() as db:
            await db.execute(delete(AuthSession).where(AuthSession.token_hash == digest(claims["sid"])))
    response.delete_cookie(COOKIE, path="/api")
    response.delete_cookie(REFRESH, path="/api/auth")
    return {"ok": True}

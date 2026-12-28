from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.context import current_user
from app.db.models import User
from app.db.session import get_session_factory
from .service import AuthService
from .utils.tokens import decode

COOKIE = "mas_access"
REFRESH = "mas_refresh"


def get_auth_service(factory: async_sessionmaker[AsyncSession] = Depends(get_session_factory)) -> AuthService:
    return AuthService(factory)


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]


def read_token(request: Request, kind="access"):
    return decode(request.cookies.get(COOKIE if kind == "access" else REFRESH, ""), kind)


async def check_write(request: Request):
    # 自定义请求头要求浏览器跨源请求先预检，应用仅允许同源调用。
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        if request.headers.get("X-Requested-With") != "MultiAgent-Search":
            raise HTTPException(403, "请求来源无效")


async def require_user(request: Request, auth: AuthServiceDep):
    user = await auth.lookup(read_token(request))
    if not user:
        raise HTTPException(401, "请重新登录")
    token = current_user.set(user)
    try:
        yield user
    finally:
        current_user.reset(token)


CurrentUserDep = Annotated[User, Depends(require_user)]


async def require_admin(user: CurrentUserDep):
    if user.role != "admin":
        raise HTTPException(403, "仅管理员可操作")

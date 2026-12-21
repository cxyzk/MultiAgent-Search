"""同源浏览器登录接口。"""
from fastapi import APIRouter, HTTPException, Request, Response

from .deps import AuthServiceDep, COOKIE, CurrentUserDep, REFRESH, read_token
from .schemas import AccountProfile, Credentials
from .service import InvalidCredentials, TooManyAttempts
from .tokens import ACCESS_TTL, TTL, issue

router = APIRouter()


def set_token(request, response, uid, sid, kind):
    access = kind == "access"
    ttl = ACCESS_TTL if access else TTL
    response.set_cookie(COOKIE if access else REFRESH, issue(uid, sid, kind, ttl),
                        path="/api" if access else "/api/auth", httponly=True,
                        secure=request.url.scheme == "https", samesite="lax",
                        max_age=int(ttl.total_seconds()))
    response.headers["Cache-Control"] = "no-store"


@router.get("/me", response_model=AccountProfile)
async def me(response: Response, user: CurrentUserDep):
    response.headers["Cache-Control"] = "no-store"
    return AccountProfile.model_validate(user, from_attributes=True)


@router.post("/login", response_model=AccountProfile)
async def login(body: Credentials, request: Request, response: Response, auth: AuthServiceDep):
    host = request.client.host if request.client else "local"
    previous = read_token(request, "refresh") or read_token(request)
    try:
        user, raw = await auth.login(body.email, body.password.get_secret_value(), host, previous)
    except TooManyAttempts as exc:
        raise HTTPException(429, str(exc)) from exc
    except InvalidCredentials as exc:
        raise HTTPException(401, str(exc)) from exc
    set_token(request, response, user.id, raw, "access")
    set_token(request, response, user.id, raw, "refresh")
    return AccountProfile.model_validate(user, from_attributes=True)


@router.post("/refresh", response_model=AccountProfile)
async def refresh(request: Request, response: Response, auth: AuthServiceDep):
    claims = read_token(request, "refresh")
    user = await auth.lookup(claims)
    if not user:
        raise HTTPException(401, "请重新登录")
    set_token(request, response, user.id, claims["sid"], "access")
    return AccountProfile.model_validate(user, from_attributes=True)


@router.post("/logout")
async def logout(request: Request, response: Response, auth: AuthServiceDep):
    claims = read_token(request, "refresh") or read_token(request)
    await auth.logout(claims)
    response.delete_cookie(COOKIE, path="/api")
    response.delete_cookie(REFRESH, path="/api/auth")
    return {"ok": True}

"""同源浏览器登录、注册和管理员用户管理接口。"""
from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from .deps import AuthServiceDep, COOKIE, CurrentUserDep, REFRESH, read_token
from .schemas import AccountProfile, CaptchaRequest, CaptchaResponse, Credentials, ManagedUser, NewAccount, Registration, UserPage
from .service import AccountCreationError, InvalidCaptcha, InvalidCredentials, TooManyAttempts
from .utils.tokens import ACCESS_TTL, TTL, issue


class AccountRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def custom_handler(request: Request):
            try:
                return await handler(request)
            except RequestValidationError as exc:
                # 校验失败时不回传请求内容，避免响应中包含密码。
                errors = [{"type": e["type"], "loc": e["loc"], "msg": e["msg"]} for e in exc.errors()]
                return JSONResponse(status_code=422, content={"detail": errors})

        return custom_handler


router = APIRouter(route_class=AccountRoute)
admin_router = APIRouter(route_class=AccountRoute)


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


def host_of(request: Request) -> str:
    return request.client.host if request.client else "local"


@router.post("/captcha", response_model=CaptchaResponse)
async def get_captcha(body: CaptchaRequest, request: Request, response: Response, auth: AuthServiceDep):
    response.headers["Cache-Control"] = "no-store"
    try:
        captcha_id, image, expires_in = await auth.create_captcha(
            host_of(request), body.previous_id, body.theme)
    except TooManyAttempts as exc:
        raise HTTPException(429, str(exc)) from exc
    return CaptchaResponse(captcha_id=captcha_id, image=image, expires_in=expires_in)


@router.post("/register", response_model=ManagedUser, status_code=201)
async def register(body: Registration, request: Request, response: Response, auth: AuthServiceDep):
    response.headers["Cache-Control"] = "no-store"
    try:
        user = await auth.register(body.email, body.display_name, body.password.get_secret_value(),
                                   body.captcha_id, body.captcha_code, host_of(request))
    except TooManyAttempts as exc:
        raise HTTPException(429, str(exc)) from exc
    except InvalidCaptcha as exc:
        raise HTTPException(400, str(exc)) from exc
    except AccountCreationError as exc:
        raise HTTPException(409, str(exc)) from exc
    return ManagedUser.model_validate(user, from_attributes=True)


@admin_router.get("/users", response_model=UserPage)
async def list_users(response: Response, auth: AuthServiceDep,
                     offset: int = Query(default=0, ge=0),
                     limit: int = Query(default=20, ge=1, le=100)):
    response.headers["Cache-Control"] = "no-store"
    users, total = await auth.list_users(offset, limit)
    return UserPage(items=[ManagedUser.model_validate(u, from_attributes=True) for u in users], total=total)


@admin_router.post("/users", response_model=ManagedUser, status_code=201)
async def add_user(body: NewAccount, response: Response, auth: AuthServiceDep):
    response.headers["Cache-Control"] = "no-store"
    try:
        user = await auth.add_user(body.email, body.display_name, body.password.get_secret_value())
    except AccountCreationError as exc:
        raise HTTPException(409, str(exc)) from exc
    return ManagedUser.model_validate(user, from_attributes=True)

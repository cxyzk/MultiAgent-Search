"""登录令牌签发和校验。"""
from datetime import UTC, datetime, timedelta
from hashlib import sha256

import jwt

from app.core.config import settings

ACCESS_TTL = timedelta(minutes=30)
TTL = timedelta(days=7)


def now():
    return datetime.now(UTC)


def digest(token: str):
    return sha256(token.encode()).hexdigest()


def issue(uid: int, sid: str, kind: str, lifetime: timedelta) -> str:
    issued = datetime.now(UTC)
    claims = dict(sub=str(uid), sid=sid, kind=kind, iat=issued, exp=issued+lifetime,
                  iss="multiagent-search", aud="web")
    return jwt.encode(claims, settings.jwt_secret.get_secret_value(), algorithm="HS256")


def decode(raw: str, kind: str):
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

"""同源转发站点图标，便于前端检查透明度和对比度。"""
import re
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from app.modules.auth.deps import require_user

router = APIRouter(dependencies=[Depends(require_user)], tags=["favicon"])

_DOMAIN = re.compile(r"^(?=.{1,253}$)(?!-)[a-z0-9-]+(?:\.[a-z0-9-]+)+$", re.I)
_MAX_BYTES = 80_000
_TIMEOUT = httpx.Timeout(4.0, connect=2.0)


def normalize_domain(value: str) -> str | None:
    host = value.strip().lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    if not _DOMAIN.fullmatch(host) or ".." in host:
        return None
    if all(part.isdigit() for part in host.split(".")):
        return None
    return host


def _looks_like_image(content_type: str, body: bytes) -> bool:
    if not body or len(body) > _MAX_BYTES:
        return False
    kind = content_type.split(";", 1)[0].strip().lower()
    if kind in {"image/png", "image/jpeg", "image/gif", "image/webp", "image/x-icon", "image/vnd.microsoft.icon"}:
        return True
    return body.startswith((b"\x89PNG", b"\x00\x00\x01\x00", b"GIF8", b"RIFF", b"\xff\xd8"))


async def fetch_favicon(domain: str) -> tuple[bytes, str] | None:
    urls = (
        f"https://www.google.com/s2/favicons?domain={quote(domain)}&sz=32",
        f"https://icons.duckduckgo.com/ip3/{quote(domain)}.ico",
    )
    async with httpx.AsyncClient(timeout=_TIMEOUT, follow_redirects=True) as client:
        for url in urls:
            try:
                response = await client.get(url)
            except httpx.HTTPError:
                continue
            content_type = response.headers.get("content-type", "image/png")
            if response.status_code == 200 and _looks_like_image(content_type, response.content):
                return response.content, content_type.split(";", 1)[0]
    return None


@router.get("/favicon")
async def get_favicon(domain: str = Query(min_length=1, max_length=253)):
    host = normalize_domain(domain)
    if host is None:
        raise HTTPException(400, "域名无效")
    found = await fetch_favicon(host)
    if found is None:
        raise HTTPException(404, "图标不可用")
    body, content_type = found
    return Response(content=body, media_type=content_type, headers={"Cache-Control": "private, max-age=86400"})

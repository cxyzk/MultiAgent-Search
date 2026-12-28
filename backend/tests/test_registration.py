import asyncio
import base64
from io import BytesIO
from uuid import uuid4

import pytest
from PIL import Image
from sqlalchemy import select

from app.db.models import User
from app.modules.auth.repositories.captcha import captcha_repository as captcha
from app.modules.auth.utils import captcha as captcha_utils
from app.modules.auth import service


@pytest.fixture(autouse=True)
def reset_captcha():
    captcha.challenges.clear()
    captcha.requests.clear()
    service.attempts.clear()
    yield
    captcha.challenges.clear()
    captcha.requests.clear()
    service.attempts.clear()


@pytest.fixture
def known_captcha(monkeypatch):
    monkeypatch.setattr(captcha_utils, "render", lambda code, theme="light": "rendered:" + code)

    async def get(client, previous=None):
        response = await client.post("/api/auth/captcha", json={"previous_id": previous})
        assert response.status_code == 200
        data = response.json()
        return {"captcha_id": data["captcha_id"], "captcha_code": data["image"].split(":", 1)[1]}

    return get


async def test_register_and_login(client, db_session, known_captcha):
    await client.post("/api/auth/logout")
    challenge = await known_captcha(client)
    password = uuid4().hex
    body = dict(email="New.User@Example.org", display_name=" 新用户 ", password=password, **challenge)
    body["captcha_code"] = body["captcha_code"].lower()
    response = await client.post("/api/auth/register", json=body)
    assert response.status_code == 201, response.text
    assert response.json()["role"] == "user"
    assert response.json()["email"] == "new.user@example.org"
    assert response.json()["display_name"] == "新用户"
    assert "password_hash" not in response.json()

    replay = await client.post("/api/auth/register", json={**body, "email": "other@example.org"})
    assert replay.status_code == 400

    duplicate = await client.post("/api/auth/register", json={**body, **await known_captcha(client)})
    assert duplicate.status_code == 409

    login = await client.post("/api/auth/login", json={"email": body["email"], "password": password})
    assert login.status_code == 200
    assert (await client.get("/api/admin/users")).status_code == 403
    denied = await client.post("/api/admin/users", json={"email": "denied@example.org", "password": password})
    assert denied.status_code == 403


async def test_captcha_required_wrong_expired_and_refreshed(client, db_session, known_captcha, monkeypatch):
    body = dict(email="captcha@example.org", password=uuid4().hex)
    assert (await client.post("/api/auth/register", json=body)).status_code == 422

    challenge = await known_captcha(client)
    wrong = await client.post("/api/auth/register", json={**body, **challenge, "captcha_code": "!!!!!"})
    assert wrong.status_code == 400
    assert (await client.post("/api/auth/register", json={**body, **challenge})).status_code == 400

    expired = await known_captcha(client)
    current = captcha.challenges.timer()
    captcha.challenges.expire(current + service.CAPTCHA_TTL + 1)
    assert (await client.post("/api/auth/register", json={**body, **expired})).status_code == 400

    old = await known_captcha(client)
    fresh = await known_captcha(client, old["captcha_id"])
    assert (await client.post("/api/auth/register", json={**body, **old})).status_code == 400

    elevated = await client.post("/api/auth/register", json={**body, **fresh, "role": "admin"})
    assert elevated.status_code == 422
    assert body["password"] not in elevated.text

    short = await client.post("/api/auth/register", json={**body, **fresh, "password": "short"})
    assert short.status_code == 422
    assert await db_session.scalar(select(User).where(User.email == body["email"])) is None

    no_csrf = await client.post("/api/auth/register", json={**body, **fresh}, headers={"X-Requested-With": ""})
    assert no_csrf.status_code == 403


async def test_admin_creates_and_lists_users(client):
    password = uuid4().hex
    body = dict(email="managed@example.org", password=password)
    responses = await asyncio.gather(
        client.post("/api/admin/users", json=body),
        client.post("/api/admin/users", json=body),
    )
    assert sorted(r.status_code for r in responses) == [201, 409]
    created = next(r.json() for r in responses if r.status_code == 201)
    assert created["display_name"] == "managed"
    assert created["role"] == "user"

    listing = await client.get("/api/admin/users", params={"limit": 1})
    assert listing.status_code == 200
    assert listing.json()["total"] == 2
    assert listing.json()["items"][0]["email"] == body["email"]
    assert "password_hash" not in listing.text

    assert (await client.post("/api/admin/users", json={**body, "email": "admin2@example.org", "role": "admin"})).status_code == 422
    login = await client.post("/api/auth/login", json=body)
    assert login.status_code == 200

    await client.post("/api/auth/logout")
    assert (await client.get("/api/admin/users")).status_code == 401
    assert (await client.post("/api/admin/users", json=body)).status_code == 401


async def test_captcha_image_and_rate_limit(client):
    response = await client.post("/api/auth/captcha", json={})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    data = response.json()
    assert set(data) == {"captcha_id", "image", "expires_in"}
    prefix, encoded = data["image"].split(",", 1)
    assert prefix == "data:image/png;base64"
    assert base64.b64decode(encoded).startswith(b"\x89PNG\r\n\x1a\n")

    for _ in range(59):
        captcha.record_request("captcha", "127.0.0.1", 60)
    assert (await client.post("/api/auth/captcha", json={})).status_code == 429


@pytest.mark.parametrize("theme,background", [("light", (245, 245, 245)), ("dark", (34, 34, 34))])
async def test_captcha_theme(client, theme, background):
    response = await client.post("/api/auth/captcha", json={"theme": theme})
    assert response.status_code == 200
    encoded = response.json()["image"].split(",", 1)[1]
    with Image.open(BytesIO(base64.b64decode(encoded))) as image:
        assert image.size == (280, 90)
        colors = {color for _, color in image.convert("RGB").getcolors(280 * 90)}
        assert background in colors

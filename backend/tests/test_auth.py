import pytest
from uuid import uuid4
from app.db.models import User
from app.db.session import SessionLocal
from app.modules.auth.service import AccountCreationError, AuthService
from app.modules.auth.passwords import hasher, verify_password
from app.modules.chat.service import SessionService
from app.modules.knowledge.service import KBService
from app.modules.agent.tools.kb_search import kb_search
from app.core.context import current_user


def test_passwords():
    password = uuid4().hex
    encoded = hasher.hash(password)
    assert encoded.startswith("$argon2id$")
    assert encoded != hasher.hash(password)
    assert verify_password(encoded, password)
    assert not verify_password(encoded, "incorrect")


@pytest.mark.asyncio(loop_scope="session")
async def test_accounts(client, db_session, chunk_store):
    await SessionService(db_session).ensure_session("original")
    password = uuid4().hex
    member = User(email="demo@example.org", display_name="Demo",
                  password_hash=hasher.hash(password), is_active=True)
    db_session.add(member)
    await db_session.commit()
    doc = (await client.post("/api/kb/documents", data=dict(title="资料", content="暴力检索"))).json()
    token = current_user.set(member)
    try:
        assert await KBService(db_session).list_titles() == ["资料"]
        result = await kb_search("暴力检索")
        assert result["citations"][0]["title"] == "资料"
        assert "暴力检索" in result["results"][0]["content"]
    finally:
        current_user.reset(token)
    assert (await client.post("/api/auth/logout")).is_success
    assert (await client.get("/api/session")).status_code == 401
    response = await client.post("/api/auth/login", json=dict(email=member.email, password=password))
    assert response.json()["role"] == "user"
    assert (await client.get("/api/session")).json() == []
    assert (await client.get("/api/session/original/messages")).status_code == 404
    assert (await client.get("/api/kb/documents")).status_code == 403
    url = f"/api/kb/documents/{doc['id']}"
    assert (await client.get(url)).status_code == 403
    assert (await client.post("/api/kb/documents", data={"content": "test"})).status_code == 403
    assert (await client.delete(url)).status_code == 403
    assert (await client.post("/api/kb/search", json={"query": "暴力检索"})).status_code == 403
    assert (await client.post("/api/auth/refresh")).is_success
    assert (await client.get("/api/auth/me")).json()["id"] == member.id
    assert (await client.post("/api/auth/logout")).is_success
    assert (await client.post("/api/auth/refresh")).status_code == 401


async def test_create_account_and_login(client):
    auth = AuthService(SessionLocal)
    password = uuid4().hex
    email = "new@example.org"
    await auth.create_account("user", email, "新用户", password)
    with pytest.raises(AccountCreationError, match="邮箱已存在"):
        await auth.create_account("user", email, "重复", password)
    response = await client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200
    assert response.json()["display_name"] == "新用户"
    assert response.json()["role"] == "user"

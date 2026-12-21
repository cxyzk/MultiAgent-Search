import os

# ★★★ 必须在 import app 之前执行 ★★★
from uuid import uuid4
os.environ["KB_BACKEND"] = "postgres"
os.environ["JWT_SECRET"] = uuid4().hex + uuid4().hex

# 2) Settings 的其余必填字段：CI 环境没有 .env，缺了会 ValidationError（import app 就炸）。
#    测试全程不真调 LLM（mock 掉了），占位值即可。
os.environ.setdefault("LLM_BASE_URL", "http://localhost:9/v1")
os.environ.setdefault("LLM_API_KEY", "test-key")
os.environ.setdefault("LLM_MODEL", "test-model")

# 3) Rerank：测试不真调 rerank API（慢且消耗额度），固定关掉。
#    同时清空 key：factory 的开关现在只看 RERANK_API_KEY，不再借道 EMBEDDING_API_KEY，
#    等于少了一道保险；这里显式补上，避免开关被误改时带着 .env 里的真 key 出网
os.environ["RERANK_ENABLED"] = "false"
os.environ["RERANK_API_KEY"] = ""

# 4) Embedding：测试同样不调外部 API（入库会降级为纯 BM25）
os.environ["EMBEDDING_API_KEY"] = ""

# 5) 查询改写：测试不调 LLM
os.environ["QUERY_REWRITE_ENABLED"] = "false"

import pytest
import pytest_asyncio
from sqlalchemy import event, text
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.db.session import engine, SessionLocal
from app.db.models import Base, User, AuthSession
from app.core.context import current_user
from app.modules.auth.deps import COOKIE
from app.modules.auth.tokens import digest, now, TTL, issue, ACCESS_TTL
from app.modules.knowledge.retrieval.retriever import bm25_retriever

# No public fallback: every connection is restricted to this run's schema.
SCHEMA = "test_" + uuid4().hex


@event.listens_for(engine.sync_engine, "do_connect")
def _test_schema(dialect, conn_rec, args, kwargs):
    kwargs["server_settings"] = {"search_path": SCHEMA}


@pytest_asyncio.fixture(scope="session")
async def _schema():
    async with engine.begin() as conn:
        await conn.execute(text(f"CREATE SCHEMA {SCHEMA}"))
        await conn.run_sync(Base.metadata.create_all)
    try:
        yield
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f"DROP SCHEMA {SCHEMA} CASCADE"))
        await engine.dispose()


@pytest_asyncio.fixture(autouse=True)
async def _clean(_schema):
    """每个测试前清空数据（子表 → 父表）+ 重置 BM25 内存索引"""
    async with SessionLocal() as db:
        for table in ("llm_calls", "chunks", "documents", "messages", "tasks", "sessions", "auth_sessions", "users"):
            await db.execute(text(f"DELETE FROM {table}"))
        admin = User(email="admin@example.org", role="admin", display_name="管理员", is_active=True)
        db.add(admin)
        await db.flush()
        db.add(AuthSession(token_hash=digest(SCHEMA), user_id=admin.id, expires_at=now()+TTL))
        await db.commit()
    current_user.set(admin)
    bm25_retriever.mark_dirty()  # ★ 全局单例，不重置会带着上个测试的索引
    yield


@pytest_asyncio.fixture
async def db_session():
    async with SessionLocal() as session:
        yield session


@pytest_asyncio.fixture
async def client():
    """不真的起 uvicorn：ASGITransport 直接在进程内调 app"""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        c.headers["X-Requested-With"] = "MultiAgent-Search"
        c.cookies.set(COOKIE, issue(current_user.get().id, SCHEMA, "access", ACCESS_TTL), domain="test.local", path="/api")
        yield c


@pytest_asyncio.fixture
def mock_agent(monkeypatch):
    """把 LLM 调用换成假 agent：不花钱、不联网，但照样触发回调（落库/推送都靠它）"""
    import app.modules.chat.service as task_service_module

    async def fake_run(query, on_progress=None, history=None,
                       on_token=None, on_message=None, **kwargs):
        if on_message:
            await on_message({"role": "assistant", "content": "固定回答"})
        return "固定回答"

    monkeypatch.setattr(task_service_module, "run_main_agent", fake_run)
    return fake_run

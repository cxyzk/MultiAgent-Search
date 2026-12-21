import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.db.models import Chunk
from app.db.session import SessionLocal
from app.modules.knowledge import service
from app.modules.knowledge.retrieval.embedding_retriever import EmbeddingRetriever
from app.modules.knowledge.router import MAX_FILE_BYTES
from app.modules.knowledge.service import KBService


@pytest.mark.asyncio(loop_scope="session")
async def test_upload_then_search(client):
    files = {"file": ("note.md",
                      "向量数据库在十万条以内用暴力检索就足够，百万级才需要 ANN 索引。".encode("utf-8"),
                      "text/markdown")}
    resp = await client.post("/api/kb/documents", files=files, data={"title": "检索笔记"})
    assert resp.status_code == 200
    doc = resp.json()
    assert doc["chunks"] >= 1

    resp = await client.post("/api/kb/search", json={"query": "暴力检索", "top_k": 1})
    hits = resp.json()["hits"]
    assert hits and "暴力检索" in hits[0]["content"]


@pytest.mark.asyncio(loop_scope="session")
async def test_search_unrelated_query_returns_empty(client):
    """不相关查询必须返回空列表。

    agent 靠这个信号决定"知识库没命中 → 转而联网搜索"，返回一堆低分噪声就等于骗它。
    """
    files = {"file": ("note.md", "向量数据库在十万条以内用暴力检索就足够。".encode("utf-8"), "text/markdown")}
    await client.post("/api/kb/documents", files=files)

    resp = await client.post("/api/kb/search", json={"query": "今天晚饭吃什么", "top_k": 3})
    assert resp.status_code == 200
    assert resp.json()["hits"] == []


@pytest.mark.asyncio(loop_scope="session")
async def test_upload_rejects_empty(client):
    files = {"file": ("empty.md", b"", "text/markdown")}
    resp = await client.post("/api/kb/documents", files=files)
    assert resp.status_code == 400


@pytest.mark.asyncio(loop_scope="session")
async def test_upload_html_converts_to_markdown(client):
    """HTML 上传：标题转 Markdown 标题、代码块转围栏，chunker 才能识别结构。"""
    html = (
        "<html><body>"
        "<h1>设计模式</h1>"
        "<p>单例模式保证全局唯一实例。</p>"
        "<pre><code>class Singleton:\n    pass</code></pre>"
        "</body></html>"
    )
    files = {"file": ("note.html", html.encode("utf-8"), "text/html")}
    resp = await client.post("/api/kb/documents", files=files)
    assert resp.status_code == 200
    doc = resp.json()
    assert doc["chunks"] >= 1

    detail = await client.get(f"/api/kb/documents/{doc['id']}")
    content = "\n".join(chunk["content"] for chunk in detail.json()["chunks"])
    assert "设计模式" in content          # 正文保留
    assert "```" in content               # 代码围栏保护住


async def test_document_lifecycle(client, db_session):
    url = "/api/kb/documents"
    response = await client.post(url, data={"content": "# 一\nalpha\n# 二\nbeta"})
    assert response.status_code == 200
    doc = response.json()
    assert doc["chunks"] == 2
    detail_url = f"{url}/{doc['id']}"
    [item] = (await client.get(url)).json()
    assert item["title"] == "粘贴文本"
    assert item["chunk_count"] == 2
    assert item["is_shared"] is False
    chunks = (await client.get(detail_url)).json()["chunks"]
    assert [chunk["seq"] for chunk in chunks] == [0, 1]

    search = "/api/kb/search"
    assert (await client.post(search, json={"query": "alpha"})).json()["hits"]
    assert (await client.delete(detail_url)).status_code == 200
    assert (await client.post(search, json={"query": "alpha"})).json()["hits"] == []
    assert await db_session.scalar(select(Chunk.id)) is None
    assert (await client.delete(detail_url)).status_code == 200
    assert (await client.get(detail_url)).status_code == 404
    assert (await client.patch(f"{detail_url}/sharing", json={"is_shared": True})).status_code == 404


async def test_invalid_uploads(client):
    url = "/api/kb/documents"
    unsupported = await client.post(url, files={"file": ("bad.xyz", b"text")})
    assert unsupported.status_code == 400
    assert "不支持的文件类型" in unsupported.json()["detail"]
    oversized = await client.post(url, files={"file": ("big.txt", b"x" * (MAX_FILE_BYTES + 1))})
    assert oversized.status_code == 413
    assert (await client.get(url)).json() == []


async def test_failed_chunk_insert_rolls_back_document(db_session, monkeypatch):
    # 第二块违反 NOT NULL 约束，触发提交阶段的真实数据库错误。
    monkeypatch.setattr(service, "split_text", lambda _: ["第一块", None])
    invalidations = []
    monkeypatch.setattr(service, "_invalidate_indexes", lambda: invalidations.append(True))
    svc = KBService(db_session)
    with pytest.raises(IntegrityError):
        await svc.add_document("不应留在库中", "正文")
    assert not db_session.in_transaction()
    assert await svc.list_documents() == []
    assert await db_session.scalar(select(Chunk.id)) is None
    assert invalidations == []


async def test_embedding_precedes_write_and_respects_sharing(db_session, monkeypatch):
    calls = []

    async def embed(texts):
        calls.append((texts, db_session.in_transaction()))
        return [[1.0, 0.0]]

    monkeypatch.setattr(service, "embedding_enabled", lambda: True)
    monkeypatch.setattr(service, "embed", embed)
    monkeypatch.setattr("app.modules.knowledge.retrieval.embedding_retriever.embed", embed)
    svc = KBService(db_session)
    doc = await svc.add_document("资料", "内容")
    assert calls == [(["资料\n内容"], False)]
    assert not db_session.in_transaction()
    for shared in (False, True, False):
        assert await svc.share(doc["id"], shared)
        hits = await EmbeddingRetriever(shared_only=True).search("内容")
        assert [hit["document_id"] for hit in hits] == ([doc["id"]] if shared else [])


async def test_embedding_failure_keeps_keyword_search(db_session, monkeypatch):
    async def unavailable(texts):
        raise TimeoutError

    monkeypatch.setattr(service, "embedding_enabled", lambda: True)
    monkeypatch.setattr(service, "embed", unavailable)
    svc = KBService(db_session)
    doc = await svc.add_document("检索", "keyword")
    hits = await service.bm25_retriever.search("keyword")
    assert hits[0]["document_id"] == doc["id"]
    assert await EmbeddingRetriever().search("keyword") == []


async def test_reindex_resumes_from_last_committed_batch(db_session, monkeypatch):
    await KBService(db_session).add_document("资料", "# A\nalpha\n# B\nbeta")
    inputs = []

    async def embed(texts):
        inputs.append(texts)
        if len(inputs) == 2:
            raise TimeoutError
        return [[1.0, 0.0] for _ in texts]

    monkeypatch.setattr(service, "embed", embed)
    with pytest.raises(TimeoutError):
        async for _ in service.reindex_embeddings(SessionLocal, batch_size=1):
            pass
    progress = [step async for step in service.reindex_embeddings(SessionLocal)]
    assert progress == [(0, 1), (1, 1)]
    assert inputs[0] != inputs[1] == inputs[2]
    assert [step async for step in service.reindex_embeddings(SessionLocal)] == [(0, 0)]

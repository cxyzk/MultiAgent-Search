"""显式指定测试服务，随机集合与临时文件隔离。"""
import os
from types import SimpleNamespace
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select, text

from app.core.config import settings
from app.core.context import current_user
from app.db.milvus import IndexUnavailable, milvus
from app.db.models import DocumentIndex
from app.db.session import SessionLocal
from app.modules.agent.tools.kb_search import kb_search
from app.modules.knowledge.services.indexing import IndexService
from app.modules.knowledge.repositories.chunk import ChunkRepository
from app.modules.knowledge.retrieval import embedding
from app.modules.knowledge.retrieval.factory import get_retriever
from app.modules.knowledge.services.knowledge import KBService, reindex_embeddings

pytestmark = pytest.mark.skipif(not os.getenv("TEST_MILVUS_URI"), reason="需要独立 Milvus Standalone 测试服务")


@pytest_asyncio.fixture(autouse=True)
async def store(monkeypatch, tmp_path):
    name = "test_" + uuid4().hex
    for key, value in dict(milvus_uri=os.environ["TEST_MILVUS_URI"],
                           kb_data_dir=tmp_path, milvus_text_collection=name + "_txt",
                           milvus_vector_collection=name + "_vec", embedding_dim=1024,
                           embedding_model="test", embedding_api_key="local-test", retriever="hybrid").items():
        monkeypatch.setattr(settings, key, value)

    async def fake(texts):
        return [([1., 0.] if "数据库" in text else [0., 1.]) + [0.] * 1022 for text in texts]
    monkeypatch.setattr(embedding, "embed", fake)
    await milvus.start()
    try:
        yield
    finally:
        for suffix in ("_txt", "_vec"):
            await milvus.run(lambda c: c.drop_collection(name + suffix), write=True)
        await milvus.close()


async def test_milvus_http_and_permissions(client, db_session, monkeypatch):
    base = "/api/kb/documents"
    resp = await client.post(base, files={"file": ("note.md", "# 第一节\n向量数据库\n# 第二节\n天气预报".encode())})
    assert resp.status_code == 200, resp.text
    doc = resp.json()
    assert doc["chunks"] == 2
    url = base + "/" + doc["id"]
    assert (await client.get(base)).json()[0]["chunk_count"] == 2
    assert [r["seq"] for r in (await client.get(url)).json()["chunks"]] == [0, 1]
    assert await db_session.scalar(text("SELECT to_regclass('chunks')")) is None
    assert (await db_session.scalar(select(DocumentIndex))).vector_count == 2
    for mode in ("bm25", "embedding", "hybrid"):
        monkeypatch.setattr(settings, "retriever", mode)
        hits = (await client.post("/api/kb/search", json={"query": "向量数据库"})).json()["hits"]
        assert hits and "向量数据库" in hits[0]["content"], (mode, hits)
        token = current_user.set(SimpleNamespace(role="user"))
        try:
            result = await kb_search("向量数据库")
            assert result["citations"][0]["chunk_id"] == hits[0]["chunk_id"]
        finally:
            current_user.reset(token)
    assert (await client.delete(url)).is_success
    assert (await client.get(url)).status_code == 404
    for name in (settings.milvus_text_collection, settings.milvus_vector_collection):
        assert not await milvus.run(lambda c: c.query(name, filter="version > 0", limit=10, output_fields=["chunk_id"]))


async def test_scoped_hybrid_and_neighbors(db_session):
    svc = KBService(db_session)
    await svc.add_document("同词干扰项", "数据库 数据库 数据库")
    doc = await svc.add_document("维护手册", "数据库 " + "x" * 496 + "检查网络配置")
    result = await kb_search("数据库", title="维护手册", top_k=1)
    hit, = result["results"]
    assert hit["document_id"] == doc["id"]
    assert hit["context"][0]["content"] == "检查网络配置"
    assert (await kb_search("数据库", document_id="absent"))["status"] == "empty"


async def test_milvus_degrade_and_reindex(db_session, monkeypatch):
    monkeypatch.setattr(settings, "embedding_api_key", "")
    svc = KBService(db_session)
    doc = await svc.add_document("测试", "向量数据库")
    assert await get_retriever().search("向量数据库")
    assert not await get_retriever().search("苹果蛋糕")
    monkeypatch.setattr(settings, "embedding_api_key", "test")
    assert [p async for p in reindex_embeddings(SessionLocal)] == [(0, 1), (1, 1)]
    monkeypatch.setattr(settings, "retriever", "embedding")
    assert (await get_retriever().search("数据库"))[0]["document_id"] == doc["id"]


async def test_milvus_recovery(client, db_session, monkeypatch):
    async def down(*args):
        raise IndexUnavailable("offline")
    with monkeypatch.context() as m:
        m.setattr(ChunkRepository, "put_text", down)
        assert (await client.post("/api/kb/documents", data={"content": "资料"})).status_code == 503
        assert (await client.get("/api/kb/documents")).json() == []
    svc = IndexService(db_session)
    assert await svc.recover() == 1
    doc, = (await client.get("/api/kb/documents")).json()
    with monkeypatch.context() as m:
        m.setattr(ChunkRepository, "delete", down)
        assert (await client.delete("/api/kb/documents/" + doc["id"])).status_code == 503
        assert not await get_retriever().search("资料")
    assert await svc.recover() == 1
    assert await svc.recover() == 0


async def test_batched_document_and_retry(db_session, monkeypatch):
    calls = 0
    async def fail_second(texts):
        nonlocal calls
        calls += 1
        if calls in (2, 4):
            raise TimeoutError
        return [[1.] + [0.] * 1023 for _ in texts]

    monkeypatch.setattr(embedding, "embed", fail_second)
    svc = KBService(db_session)
    data = "\n".join(f"# Section {i}\nword{i}" for i in range(133))
    doc = await svc.add_document("大文档", data)
    assert doc["chunks"] == 133
    detail = await svc.get_document(doc["id"])
    assert [r["seq"] for r in detail["chunks"]] == list(range(133))
    with pytest.raises(TimeoutError):
        async for _ in reindex_embeddings(SessionLocal, batch_size=64):
            pass
    progress = [p async for p in reindex_embeddings(SessionLocal, batch_size=64)]
    assert progress[-1][0] == progress[-1][1] == 133 - 64
    await svc.delete_document(doc["id"])
    assert await svc.list_documents() == []


async def test_retrieval_corpus(db_session, monkeypatch):
    from pathlib import Path

    import yaml
    from evals.retrieval_runner import CASES_PATH, build, eval_mode, summarize

    monkeypatch.setattr(settings, "embedding_api_key", "")
    docs = Path(__file__).resolve().parents[2] / "eval_data" / "docs"
    cases = yaml.safe_load(CASES_PATH.read_text(encoding="utf8"))
    svc = KBService(db_session)
    for path in sorted(docs.glob("*.md")):
        await svc.add_document(path.stem, path.read_text(encoding="utf8"))
    rows = await eval_mode("bm25", build(["bm25"])["bm25"], cases)
    assert not [row for row in rows if "error" in row]
    # 切换前的 33 题基线，首位命中 29 题，前五命中全部。
    counts = summarize(rows)
    print("BM25", counts)
    assert counts["hit5"] == 1
    assert counts["hit1"] >= 29 / 33


async def test_deleted_while_reranking(db_session, monkeypatch):
    svc = KBService(db_session)
    doc = await svc.add_document("资料", "数据库")

    async def remove_document(query, hits, top_n):
        assert len(hits) == 1
        await svc.delete_document(doc["id"])
        return hits

    monkeypatch.setattr("app.modules.knowledge.retrieval.reranked_retriever.rerank", remove_document)
    from app.modules.knowledge.retrieval.factory import build_retriever
    retriever = build_retriever("hybrid", rerank=True)
    assert await retriever.search("数据库") == []


async def test_vector_dimension_mismatch_keeps_bm25(db_session, monkeypatch):
    async def wrong_model(texts):
        return [[1., 2.] for _ in texts]
    monkeypatch.setattr(embedding, "embed", wrong_model)
    doc = await KBService(db_session).add_document("示例", "数据库")
    hits = await get_retriever().search("数据库")
    assert hits[0]["document_id"] == doc["id"]
    assert (await db_session.scalar(select(DocumentIndex))).vector_count == 0

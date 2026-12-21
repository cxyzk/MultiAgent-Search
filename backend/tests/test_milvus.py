"""显式指定测试服务，随机集合与临时文件隔离。"""
import os
from types import SimpleNamespace
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.core.config import settings
from app.core.context import current_user
from app.db.milvus import IndexUnavailable, milvus
from app.db.models import Chunk, DocumentIndex
from app.db.session import SessionLocal
from app.modules.agent.tools.kb_search import kb_search
from app.modules.knowledge.indexing import IndexService
from app.modules.knowledge.repositories.chunk import ChunkRepository
from app.modules.knowledge.retrieval import embedding
from app.modules.knowledge.retrieval.factory import get_retriever
from app.modules.knowledge.service import KBService, reindex_embeddings

pytestmark = pytest.mark.skipif(not os.getenv("TEST_MILVUS_URI"), reason="需要独立 Milvus Standalone 测试服务")


@pytest_asyncio.fixture(autouse=True)
async def store(monkeypatch, tmp_path):
    name = "test_" + uuid4().hex
    for key, value in dict(kb_backend="milvus", milvus_uri=os.environ["TEST_MILVUS_URI"],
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
    assert await db_session.scalar(select(Chunk.id)) is None
    assert (await db_session.scalar(select(DocumentIndex))).vector_count == 2
    for mode in ("bm25", "embedding", "hybrid"):
        monkeypatch.setattr(settings, "retriever", mode)
        hits = (await client.post("/api/kb/search", json={"query": "向量数据库"})).json()["hits"]
        assert hits and "向量数据库" in hits[0]["content"], (mode, hits)
    for shared in (False, True, False):
        assert (await client.patch(url + "/sharing", json={"is_shared": shared})).is_success
        token = current_user.set(SimpleNamespace(role="user"))
        try:
            assert bool((await kb_search("向量数据库"))["results"]) == shared
        finally:
            current_user.reset(token)
    assert (await client.delete(url)).is_success
    assert (await client.get(url)).status_code == 404
    for name in (settings.milvus_text_collection, settings.milvus_vector_collection):
        assert not await milvus.run(lambda c: c.query(name, filter="version > 0", limit=10, output_fields=["chunk_id"]))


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


async def test_milvus_migration_preserves_ids(db_session, monkeypatch):
    monkeypatch.setattr(settings, "kb_backend", "postgres")
    await KBService(db_session).add_document("旧文档", "数据库检索")
    old_id = await db_session.scalar(select(Chunk.id))
    monkeypatch.setattr(settings, "kb_backend", "milvus")
    svc = IndexService(db_session)
    assert await svc.migrate() == 1
    assert await svc.migrate() == 0
    assert (await get_retriever().search("数据库"))[0]["chunk_id"] == old_id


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
    scores = {}
    for backend in ("postgres", "milvus"):
        monkeypatch.setattr(settings, "kb_backend", backend)
        svc = KBService(db_session)
        if backend == "postgres":
            for path in sorted(docs.glob("*.md")):
                await svc.add_document(path.stem, path.read_text(encoding="utf8"))
        else:
            await IndexService(db_session).migrate()
        rows = await eval_mode("bm25", build(["bm25"])["bm25"], cases)
        assert not [row for row in rows if "error" in row]
        counts = summarize(rows)
        print(backend, counts, [(row["id"], row["top5"]) for row in rows if not row["first_rank"]])
        scores[backend] = counts
    assert scores["milvus"]["hit5"] >= scores["postgres"]["hit5"]
    assert scores["milvus"]["hit1"] >= scores["postgres"]["hit1"]


async def test_revoked_while_reranking(db_session, monkeypatch):
    svc = KBService(db_session)
    doc = await svc.add_document("资料", "数据库")
    await svc.share(doc["id"], True)

    async def revoke(query, hits, top_n):
        assert len(hits) == 1
        await svc.share(doc["id"], False)
        return hits

    monkeypatch.setattr("app.modules.knowledge.retrieval.reranked_retriever.rerank", revoke)
    from app.modules.knowledge.retrieval.factory import build_retriever
    retriever = build_retriever("hybrid", shared_only=True, rerank=True)
    assert await retriever.search("数据库") == []


async def test_vector_dimension_mismatch_keeps_bm25(db_session, monkeypatch):
    async def wrong_model(texts):
        return [[1., 2.] for _ in texts]
    monkeypatch.setattr(embedding, "embed", wrong_model)
    doc = await KBService(db_session).add_document("示例", "数据库")
    hits = await get_retriever().search("数据库")
    assert hits[0]["document_id"] == doc["id"]
    assert (await db_session.scalar(select(DocumentIndex))).vector_count == 0

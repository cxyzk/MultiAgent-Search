import asyncio

import pytest

from app.core.config import settings
from app.db.milvus import IndexUnavailable
from app.modules.agent.tools.kb_search import kb_search
from app.modules.knowledge.repositories.chunk import ChunkRepository
from app.modules.knowledge.retrieval import candidates, embedding, reranked_retriever
from app.modules.knowledge.services.knowledge import KBService


@pytest.mark.parametrize("query", ["ORA-00942", "Redis 分布式锁如何续期？", "asyncio.TaskGroup", "帮我查一下 E1234"])
async def test_clear_query_avoids_llm(monkeypatch, chunk_store, query):
    monkeypatch.setattr(settings, "query_rewrite_enabled", True)

    async def unexpected(*args):
        pytest.fail("清晰问题不应改写")

    monkeypatch.setattr(candidates, "rewrite_query", unexpected)
    assert (await kb_search(query))["status"] == "empty"


async def test_rewrite_failure_keeps_original(db_session, monkeypatch, chunk_store):
    monkeypatch.setattr(settings, "query_rewrite_enabled", True)
    await KBService(db_session).add_document("手册", "ORA-00942 表不存在")
    calls = []

    def unavailable():
        calls.append(True)
        raise TimeoutError()

    monkeypatch.setattr("app.modules.knowledge.retrieval.query_rewrite.get_llm_client", unavailable)
    result = await kb_search("ORA-00942 是怎么回事？")
    assert calls == [True]
    assert result["results"][0]["title"] == "手册"


async def test_original_and_rewrites_parallel_scoped_before_hybrid_and_rerank(
    client, db_session, monkeypatch, chunk_store,
):
    async def embed(texts):
        return [[1., 0.] for _ in texts]

    monkeypatch.setattr(settings, "embedding_api_key", "test")
    monkeypatch.setattr(settings, "retriever", "hybrid")
    monkeypatch.setattr(embedding, "embed", embed)
    svc = KBService(db_session)
    other = await svc.add_document("干扰文档", "ERR-1234 缓存失败")
    doc = await svc.add_document("运行手册", "ERR-1234 缓存故障")
    query = "帮我查一下 ERR-1234 是怎么回事？"
    monkeypatch.setattr(settings, "query_rewrite_enabled", True)
    monkeypatch.setattr(settings, "rerank_enabled", True)
    monkeypatch.setattr(settings, "rerank_api_key", "test")

    async def rewrite(original):
        assert original == query
        return [" 缓存 ", "缓存", " ", original]

    monkeypatch.setattr(candidates, "rewrite_query", rewrite)
    calls, rankings = [], []
    search = ChunkRepository.search
    both = asyncio.Event()

    async def scoped(self, q, visible, limit, *, dense):
        assert set(visible) == {doc["id"]}
        calls.append((q, dense))
        if len(calls) == 4:
            both.set()
        await asyncio.wait_for(both.wait(), 3)
        return await search(self, q, visible, limit, dense=dense)

    async def rerank(original, hits, top_n):
        rankings.append(original)
        assert [h["document_id"] for h in hits] == [doc["id"]]
        return hits[:top_n]

    monkeypatch.setattr(ChunkRepository, "search", scoped)
    monkeypatch.setattr(reranked_retriever, "rerank", rerank)
    result = await kb_search(query, title="运行手册", top_k=1)
    assert result["status"] == "ok"
    assert result["results"][0]["document_id"] == doc["id"]
    assert len(calls) == 4 and sum(dense for _, dense in calls) == 2
    assert any("1234" in q for q, dense in calls if not dense)
    assert rankings == [query]
    # 两个条件取交集。不能回退全库，也不能先精排再过滤。
    assert (await kb_search(query, title="运行手册", document_id=other["id"]))["status"] == "empty"
    assert len(calls) == 4 and rankings == [query]
    response = await client.post("/api/kb/search", json={"query": "缓存", "document_id": doc["id"]})
    assert response.json()["hits"][0]["document_id"] == doc["id"]
    assert len(calls) == 6


async def test_exact_codes_generic_noise_and_partial_evidence(db_session, chunk_store):
    svc = KBService(db_session)
    await svc.add_document("网络", "ERR-12345 连接超时问题解决方法")
    await svc.add_document("缓存", "ERR-1234 缓存失效")
    assert (await kb_search("证书问题解决方法"))["status"] == "empty"
    assert (await kb_search("ERR-123"))["status"] == "empty"
    result = await kb_search("ERR-1234 连接超时")
    assert [r["title"] for r in result["results"]] == ["缓存"]
    assert (await kb_search("ERR-1234 和 ERR-9999"))["status"] == "partial"
    assert (await kb_search("缓存 分片 数据迁移 一致性"))["status"] == "partial"


async def test_neighbor_excerpt_and_degraded_reads(db_session, chunk_store, monkeypatch):
    svc = KBService(db_session)
    text = "alpha " + "x" * 494 + "next step" + "\n# 新章节\n不要跨章节"
    await svc.add_document("说明", text)
    await svc.add_document("其他", "其他文档")
    result = await kb_search("alpha", top_k=1)
    hit, = result["results"]
    after, = hit["context"]
    assert after["position"] == "after" and "next step" in after["content"]
    assert len(after["content"]) <= 200 and len(result["citations"]) == 1
    assert (await kb_search("next"))["results"][0]["context"][0]["position"] == "before"
    assert all(not h.get("context") for h in (await kb_search("alpha next"))["results"])

    async def down(*args, **kwargs):
        raise IndexUnavailable()

    monkeypatch.setattr(ChunkRepository, "neighbors", down)
    assert "context" not in (await kb_search("alpha"))["results"][0]
    monkeypatch.setattr(ChunkRepository, "search", down)
    assert (await kb_search("alpha"))["status"] == "error"

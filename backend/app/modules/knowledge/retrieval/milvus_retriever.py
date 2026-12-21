"""检索前按版本过滤，在返回给精排、Agent 或 HTTP 之前重新核对权限。"""
import asyncio
import logging

from app.core.config import settings
from app.db.milvus import IndexUnavailable
from app.db.session import SessionLocal
from ..indexing import encode
from ..repositories.chunk import ChunkRepository
from ..repositories.document import DocumentRepository
from .embedding import embedding_enabled
from .retriever import BM25Scorer, tokenize

logger = logging.getLogger(__name__)


async def visible(shared_only, dense=False):
    async with SessionLocal() as db:
        return await DocumentRepository(db).visible(
            shared_only=shared_only, dense=dense, model=settings.embedding_model,
            collection=settings.milvus_vector_collection,
        )


async def permitted(hits, shared_only):
    if not hits:
        return []
    allowed = await visible(shared_only)
    return [h for h in hits if allowed.get(h["document_id"]) == h["version"]]


def _rank_text(query, hits, limit, corpus_size):
    # 跨文档排序使用同一批候选的统计量。
    rows = [(h["chunk_id"], h["document_id"], h["content"], h["title"]) for h in hits]
    versions = {h["document_id"]: h["version"] for h in hits}
    ranked = BM25Scorer(rows).rank(query, len(rows), corpus_size=corpus_size)
    # 同篇文档的相邻切片常高度重叠，优先保证不同来源，再补足数量。
    seen, unique, other = set(), [], []
    for row in ranked:
        doc_id = row["document_id"]
        row["version"] = versions[doc_id]
        (other if doc_id in seen else unique).append(row)
        seen.add(doc_id)
    return (unique + other)[:limit]


class MilvusRetriever:
    def __init__(self, *, dense, shared_only, fallback=False):
        self.dense = dense
        self.shared_only = shared_only
        self.fallback = fallback
        self.repo = ChunkRepository()

    async def search(self, query: str, top_k: int = 5):
        if self.dense:
            scope = await visible(self.shared_only, True)
        else:
            async with SessionLocal() as db:
                scope, corpus_size = await DocumentRepository(db).text_scope(shared_only=self.shared_only)
        original = query
        if not scope or top_k <= 0:
            return []
        if self.dense:
            try:
                if not embedding_enabled():
                    raise ValueError("未配置向量模型")
                query = (await encode([query]))[0]
            except Exception as exc:
                if not self.fallback:
                    raise IndexUnavailable("向量检索暂时不可用") from exc
                logger.warning("查询向量生成失败，保留 BM25 (%s)", type(exc).__name__)
                return []
        else:
            query = " ".join(await asyncio.to_thread(tokenize, query))
            if not query:
                return []
        try:
            limit = top_k if self.dense else max(96, top_k)
            hits = await self.repo.search(query, scope, limit, dense=self.dense)
            if not self.dense and hits:
                hits = await asyncio.to_thread(_rank_text, original, hits, top_k, corpus_size)
        except IndexUnavailable:
            if self.dense and self.fallback:
                return []
            raise
        return await permitted(hits, self.shared_only)


class CheckedResults:
    def __init__(self, retriever, shared_only):
        self.retriever = retriever
        self.shared_only = shared_only

    async def search(self, query: str, top_k: int = 5):
        hits = await self.retriever.search(query, top_k)
        allowed = await permitted(hits, self.shared_only)
        return [{key: row[key] for key in ("chunk_id", "document_id", "title", "content", "score")}
                for row in allowed]

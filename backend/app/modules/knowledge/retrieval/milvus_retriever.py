"""检索前按版本过滤，在返回给精排、Agent 或 HTTP 之前重新核对发布状态和版本。"""
import asyncio
import logging

from app.core.config import settings
from app.db.milvus import IndexUnavailable
from app.db.session import SessionLocal
from ..services.indexing import encode
from ..repositories.chunk import ChunkRepository
from ..repositories.document import DocumentRepository
from .embedding import embedding_enabled
from .retriever import BM25Scorer, query_terms

logger = logging.getLogger(__name__)


async def visible(*, dense=False, document=None):
    async with SessionLocal() as db:
        return await DocumentRepository(db).visible(
            dense=dense, model=settings.embedding_model, document=document,
            collection=settings.milvus_vector_collection,
        )


async def published_hits(hits, document=None):
    if not hits:
        return []
    allowed = await visible(document=document)
    return [h for h in hits if allowed.get(h["document_id"]) == h["version"]]


def _rank_text(query, hits, limit, corpus_size):
    # 跨文档排序使用同一批候选的统计量。
    rows = [(h["chunk_id"], h["document_id"], h["content"], h["title"]) for h in hits]
    by_id = {h["chunk_id"]: h for h in hits}
    ranked = BM25Scorer(rows).rank(query, len(rows), corpus_size=corpus_size)
    # 同篇文档的相邻切片常高度重叠，优先保证不同来源，再补足数量。
    seen, unique, other = set(), [], []
    for row in ranked:
        doc_id = row["document_id"]
        original = by_id[row["chunk_id"]]
        row.update(version=original["version"], seq=original["seq"])
        (other if doc_id in seen else unique).append(row)
        seen.add(doc_id)
    return (unique + other)[:limit]


class MilvusRetriever:
    def __init__(self, *, dense, fallback=False, document=None):
        self.document = document
        self.dense = dense
        self.fallback = fallback
        self.repo = ChunkRepository()

    async def search(self, query: str, top_k: int = 5):
        if self.dense:
            scope = await visible(dense=True, document=self.document)
        else:
            async with SessionLocal() as db:
                scope, corpus_size = await DocumentRepository(db).text_scope(self.document)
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
            query = " ".join(await asyncio.to_thread(query_terms, query))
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
        return hits


async def expand_neighbors(hits):
    """最多补齐前两个命中的上下文。相邻片段单列，避免改变命中数和原文。"""
    selected = {(h["document_id"], h["version"], h["seq"]) for h in hits}
    targets = {}
    for hit in hits[:2]:
        for offset in (-1, 1):
            seq = hit["seq"] + offset
            pos = (hit["document_id"], hit["version"], seq)
            if seq >= 0 and pos not in selected:
                targets.setdefault(pos, (hit, offset))
    if not targets:
        return
    try:
        rows = await ChunkRepository().neighbors(set(targets))
    except IndexUnavailable:
        logger.warning("相邻片段读取失败，保留已命中片段")
        return
    for row in sorted(rows, key=lambda r: r["seq"]):
        pos = (row["document_id"], row["version"], row["seq"])
        if pos not in targets:
            continue
        hit, offset = targets[pos]
        left, right = (row, hit) if offset < 0 else (hit, row)
        # 切分器会在段首写入标题路径，遇到新章节就停止扩展。
        if (right["content"].startswith("## ")
                and right["content"].partition("\n")[0] != left["content"].partition("\n")[0]):
            continue
        excerpt = row["content"][-200:] if offset < 0 else row["content"][:200]
        hit.setdefault("context", []).append({
            "chunk_id": row["chunk_id"], "position": "before" if offset < 0 else "after", "content": excerpt,
        })


class CheckedResults:
    def __init__(self, retriever, *, document=None, expand=False):
        self.retriever = retriever
        self.document = document
        self.expand = expand

    async def search(self, query: str, top_k: int = 5):
        hits = await self.retriever.search(query, top_k)
        if self.expand and hits:
            await expand_neighbors(hits)
        allowed = await published_hits(hits, self.document)
        fields = ("chunk_id", "document_id", "title", "content", "score", "context")
        return [{key: row[key] for key in fields if key in row} for row in allowed]

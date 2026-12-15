"""按配置选择检索器：BM25 / 向量 / 混合，可再包一层 rerank（两阶段）。"""
from app.core.context import admin_scope
from app.core.config import settings
from .embedding_retriever import EmbeddingRetriever, embedding_retriever
from .hybrid_retriever import HybridRetriever
from .reranked_retriever import RerankedRetriever
from .retriever import BM25Retriever, bm25_retriever

_hybrid = HybridRetriever(bm25_retriever, embedding_retriever)


def _base_retriever():
    mode = settings.retriever
    # 共享索引只在本轮查询中复用，撤销共享后下一轮不会命中旧缓存。
    if not admin_scope():
        bm = BM25Retriever(shared_only=True)
        emb = EmbeddingRetriever(shared_only=True)
        if mode == "hybrid":
            return HybridRetriever(bm, emb)
        return emb if mode == "embedding" else bm
    if mode == "embedding":
        return embedding_retriever
    if mode == "hybrid":
        return _hybrid
    return bm25_retriever


def get_retriever():
    base = _base_retriever()
    # rerank 用自己的一组 RERANK_* 配置，和 embedding 完全独立
    if settings.rerank_enabled and settings.rerank_api_key:
        return RerankedRetriever(base)
    return base

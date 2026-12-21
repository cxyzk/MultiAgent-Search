"""API、Agent 和评测共用同一检索策略。"""
from app.core.context import admin_scope
from app.core.config import settings
from .embedding_retriever import EmbeddingRetriever, embedding_retriever
from .hybrid_retriever import HybridRetriever
from .milvus_retriever import CheckedResults, MilvusRetriever
from .reranked_retriever import RerankedRetriever
from .retriever import BM25Retriever, bm25_retriever


def build_retriever(mode: str, *, shared_only: bool, rerank: bool):
    if settings.kb_backend == "milvus":
        bm = MilvusRetriever(dense=False, shared_only=shared_only)
        emb = MilvusRetriever(dense=True, shared_only=shared_only, fallback=mode == "hybrid")
    elif shared_only:
        bm = BM25Retriever(shared_only=True)
        emb = EmbeddingRetriever(shared_only=True)
    else:
        bm, emb = bm25_retriever, embedding_retriever

    if mode == "hybrid":
        base = HybridRetriever(bm, emb)
    elif mode == "embedding":
        base = emb
    else:
        base = bm
    if rerank:
        base = RerankedRetriever(base)
    if settings.kb_backend == "milvus":
        return CheckedResults(base, shared_only)
    return base


def get_retriever():
    return build_retriever(settings.retriever, shared_only=not admin_scope(),
                           rerank=bool(settings.rerank_enabled and settings.rerank_api_key))

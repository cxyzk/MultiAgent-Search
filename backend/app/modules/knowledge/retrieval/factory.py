"""API、Agent 和评测共用同一检索策略。"""
from app.core.config import settings
from .hybrid_retriever import HybridRetriever
from .milvus_retriever import CheckedResults, MilvusRetriever
from .reranked_retriever import RerankedRetriever


def build_retriever(mode: str, *, rerank: bool):
    bm = MilvusRetriever(dense=False)
    emb = MilvusRetriever(dense=True, fallback=mode == "hybrid")
    if mode == "hybrid":
        base = HybridRetriever(bm, emb)
    elif mode == "embedding":
        base = emb
    else:
        base = bm
    if rerank:
        base = RerankedRetriever(base)
    return CheckedResults(base)


def get_retriever():
    return build_retriever(settings.retriever,
                           rerank=bool(settings.rerank_enabled and settings.rerank_api_key))

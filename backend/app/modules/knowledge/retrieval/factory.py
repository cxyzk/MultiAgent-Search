"""API、Agent 和评测共用同一检索策略。"""
from app.core.config import settings
from ..schemas import DocumentFilter
from .candidates import QueryCandidates
from .hybrid_retriever import HybridRetriever
from .milvus_retriever import CheckedResults, MilvusRetriever
from .reranked_retriever import RerankedRetriever


def build_retriever(mode: str, *, rerank: bool, document: DocumentFilter | None = None, agent=False):
    bm = MilvusRetriever(dense=False, document=document)
    emb = MilvusRetriever(dense=True, fallback=mode == "hybrid", document=document)
    if mode == "hybrid":
        base = HybridRetriever(bm, emb)
    elif mode == "embedding":
        base = emb
    else:
        base = bm
    if agent:
        base = QueryCandidates(base)
    if rerank:
        base = RerankedRetriever(base, document=document)
    return CheckedResults(base, document=document, expand=agent)


def get_retriever(*, document: DocumentFilter | None = None, agent=False):
    return build_retriever(settings.retriever, document=document, agent=agent,
                           rerank=bool(settings.rerank_enabled and settings.rerank_api_key))

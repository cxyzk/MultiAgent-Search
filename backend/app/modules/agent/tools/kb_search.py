"""主 Agent 的知识库工具。仅针对本次命中的证据给出提示。"""
import asyncio

from app.core.tool_schema import tool_schema
from app.db.milvus import IndexUnavailable
from app.modules.knowledge.retrieval.candidates import error_codes
from app.modules.knowledge.retrieval.factory import get_retriever
from app.modules.knowledge.retrieval.retriever import query_terms, tokenize
from .schemas import KbSearchArgs


KB_SEARCH_TOOL_SCHEMA = tool_schema(
    "kb_search",
    "检索管理员发布的共享文档。内部资料优先查库，可限定文档。保留用户原始术语和错误码。",
    KbSearchArgs,
)


def _partial_match(query, hits):
    # 词面覆盖仅提示主 Agent 检查证据，不用它否定语义召回。
    evidence = "\n".join(f"{h['title']}\n{h['content']}" for h in hits)
    codes = error_codes(query)
    if codes:
        return not codes.issubset(error_codes(evidence))
    terms = set(query_terms(query))
    return len(terms.intersection(tokenize(evidence))) * 2 < len(terms)


async def kb_search(query: str, top_k: int = 5, *, document_id: str | None = None,
                    title: str | None = None) -> dict:
    args = KbSearchArgs(query=query, top_k=top_k, document_id=document_id, title=title)
    retriever = get_retriever(document=args, agent=True)
    try:
        hits = await retriever.search(args.query, args.top_k)
    except IndexUnavailable:
        return {"status": "error", "error": "知识库索引暂时不可用，未能检索本地资料", "results": []}
    if not hits:
        scope = "指定文档" if args.document_id or args.title else "知识库"
        return {"status": "empty", "results": [], "note": f"{scope}内未命中相关片段，请核对标题或关键词"}

    partial = await asyncio.to_thread(_partial_match, args.query, hits)
    result = {
        "status": "partial" if partial else "ok",
        "results": hits,
        "citations": [
            {"title": h["title"], "chunk_id": h["chunk_id"], "score": h["score"]}
            for h in hits
        ],
    }
    if partial:
        result["note"] = "原查询的词面覆盖不足，请核对原文是否支持结论，必要时在相同范围内换关键词补查"
    return result

"""主 Agent 的多查询召回。先合并候选，再用原问题做一次精排。"""
import asyncio
import re

from app.core.config import settings
from app.db.milvus import IndexUnavailable
from .hybrid_retriever import RRF_K
from .query_rewrite import needs_rewrite, rewrite_query

# 只对明确的错误标识强制精确匹配，普通技术词仍允许语义召回。
_CODE = re.compile(
    r"(?<![a-z0-9_])(?:0x[0-9a-f]{4,}|(?:ERR(?:OR)?|ORA|SQLSTATE|E)[-_ :]*[0-9]{2,}"
    r"|ERR_[a-z][a-z0-9_]+)(?![a-z0-9_])", re.I | re.ASCII,
)


def error_codes(text: str) -> set[str]:
    return {match.casefold() for match in _CODE.findall(text)}


class QueryCandidates:
    def __init__(self, base):
        self.base = base

    async def search(self, query: str, top_k: int = 5):
        queries = [query]
        if settings.query_rewrite_enabled and needs_rewrite(query):
            seen = {query.casefold()}
            for variant in await rewrite_query(query):
                variant = variant.strip()
                if variant and variant.casefold() not in seen:
                    queries.append(variant)
                    seen.add(variant.casefold())
                if len(queries) == 4:
                    break

        codes = error_codes(query)
        if not codes and len(queries) == 1:
            return await self.base.search(query, top_k)
        limit = max(top_k, 20) if codes else top_k

        async def recall(q):
            try:
                return await self.base.search(q, limit)
            except IndexUnavailable:
                if q == query:
                    raise
                return []

        batches = await asyncio.gather(*(recall(q) for q in queries))
        # 不同查询的 BM25 原始分数没有共同尺度。按排名融合，原查询权重等于所有改写之和。
        scores, rows = {}, {}
        for index, batch in enumerate(batches):
            weight = 1 if index == 0 else 1 / (len(batches) - 1)
            for rank, row in enumerate(batch, 1):
                if codes and not codes.intersection(error_codes(row["title"] + "\n" + row["content"])):
                    continue
                key = row["chunk_id"]
                rows.setdefault(key, row)
                scores[key] = scores.get(key, 0) + weight / (RRF_K + rank)
        keys = sorted(scores, key=scores.get, reverse=True)[:top_k]
        if len(batches) == 1:
            return [rows[key] for key in keys]
        return [dict(rows[key], score=round(scores[key], 6)) for key in keys]

"""知识库业务流程，负责文档处理、事务边界和索引失效。"""
import asyncio
import logging
import os
import uuid
from collections.abc import AsyncIterator

import numpy as np
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.core.context import admin_scope, current_user
from app.db.session import transaction
from .chunker import split_text
from .extract import extract_text
from .repository import KBRepository
from .indexing import IndexService, InvalidDocument
from .retrieval.embedding import embed, embedding_enabled
from .retrieval.embedding_retriever import embedding_retriever
from .retrieval.factory import get_retriever
from .retrieval.retriever import bm25_retriever

logger = logging.getLogger(__name__)


def _invalidate_indexes() -> None:
    bm25_retriever.mark_dirty()
    embedding_retriever.mark_dirty()


class KBService:
    def __init__(self, db: AsyncSession, repo: KBRepository | None = None):
        self.db = db
        self.index = IndexService(db) if settings.kb_backend == "milvus" else None
        self.repo = repo if repo is not None else KBRepository(db)

    async def add_file(self, name: str, raw: bytes, title: str | None = None) -> dict:
        try:
            text = await asyncio.to_thread(extract_text, name, raw)
        except ValueError as exc:
            raise InvalidDocument(str(exc)) from exc
        except Exception as exc:
            raise InvalidDocument(f"文件解析失败：{type(exc).__name__}: {exc}") from exc
        doc_title = title or os.path.splitext(os.path.basename(name))[0]
        return await self.add_document(doc_title, text, source=name, raw=raw)

    async def add_document(self, title: str, content: str, source: str | None = None, *,
                           raw: bytes | None = None) -> dict:
        if not content.strip():
            raise InvalidDocument("内容为空")

        owner_id = current_user.get().id
        doc_id = uuid.uuid4().hex
        pieces = split_text(content)
        if self.index:
            await self.index.upload(doc_id, owner_id, title, source, raw if raw is not None else content.encode(), pieces)
            return {"id": doc_id, "title": title, "chunks": len(pieces)}

        # 先完成外部调用和向量编码，避免在等待模型期间占用写事务。
        vectors: list[list[float]] = []
        if embedding_enabled():
            try:
                vectors = await embed([f"{title}\n{piece}" for piece in pieces])
            except Exception as exc:
                logger.warning("embedding 失败，降级为纯 BM25: %s", exc)
        chunks = [
            (piece, np.asarray(vectors[seq], dtype=np.float32).tobytes() if vectors else None)
            for seq, piece in enumerate(pieces)
        ]

        async with transaction(self.db):
            await self.repo.add_document(
                document_id=doc_id, owner_id=owner_id, title=title, source=source, chunks=chunks,
            )
        _invalidate_indexes()
        return {"id": doc_id, "title": title, "chunks": len(pieces)}

    async def get_document(self, document_id: str) -> dict | None:
        if self.index:
            async with transaction(self.db):
                result = await self.index.catalog.find(document_id)
            if not result or result[1].state != "ready":
                return None
            doc, index = result
            records = await self.index.chunks.read(index)
            return {
                "id": doc.id, "title": doc.title, "source": doc.source, "created_at": doc.created_at,
                "chunks": [{"seq": row["seq"], "content": row["content"]} for row in records],
            }
        doc = await self.repo.get_document(document_id)
        if doc is None:
            return None
        rows = await self.repo.list_chunks(document_id)
        return {
            "id": doc.id, "title": doc.title, "source": doc.source,
            "created_at": doc.created_at,
            "chunks": [{"seq": seq, "content": content} for seq, content in rows],
        }

    async def list_titles(self, limit: int = 50) -> list[str]:
        """主 Agent 只接收当前用户可检索的文档标题。"""
        if self.index:
            return await self.index.catalog.titles(shared_only=not admin_scope(), limit=limit)
        return await self.repo.list_titles(shared_only=not admin_scope(), limit=limit)

    async def list_documents(self) -> list[dict]:
        if self.index:
            return [dict(row) for row in await self.index.catalog.documents()]
        return [dict(row) for row in await self.repo.list_documents()]

    async def delete_document(self, document_id: str) -> None:
        if self.index:
            return await self.index.delete(document_id)
        async with transaction(self.db):
            deleted = await self.repo.delete_document(document_id)
        if deleted:
            _invalidate_indexes()

    async def share(self, document_id: str, shared: bool) -> bool:
        async with transaction(self.db):
            if self.index:
                return await self.index.catalog.share(document_id, shared)
            return await self.repo.set_shared(document_id, shared)

    async def search(self, query: str, top_k: int) -> dict:
        hits = await get_retriever().search(query, top_k)
        return {"query": query, "hits": hits}


async def reindex_embeddings(factory: async_sessionmaker[AsyncSession],
                             batch_size: int = 16) -> AsyncIterator[tuple[int, int]]:
    """补齐缺少的向量。按批提交进度，模型调用期间不占用连接。"""
    if settings.kb_backend == "milvus":
        async with factory() as db:
            async for step in IndexService(db).reindex(batch_size):
                yield step
        return
    async with factory() as db:
        rows = await KBRepository(db).missing_embeddings()
    yield 0, len(rows)
    for i in range(0, len(rows), batch_size):
        batch = rows[i:i + batch_size]
        vectors = await embed([f"{title}\n{content}" for _, content, title in batch])
        async with factory.begin() as db:
            repo = KBRepository(db)
            for (chunk_id, _, _), vector in zip(batch, vectors, strict=True):
                await repo.set_embedding(chunk_id, np.asarray(vector, dtype=np.float32).tobytes())
        embedding_retriever.mark_dirty()
        yield i + len(batch), len(rows)

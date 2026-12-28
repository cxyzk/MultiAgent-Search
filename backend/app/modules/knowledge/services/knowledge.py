"""知识库业务流程，负责文档处理与知识库访问。"""
import asyncio
import os
import uuid
from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.context import current_user
from app.db.session import transaction
from ..utils.chunker import split_text
from ..utils.extract import extract_text
from ..repositories.chunk import ChunkRepository
from ..repositories.document import DocumentRepository
from .indexing import IndexService, InvalidDocument
from ..retrieval.factory import get_retriever
from ..schemas import DocumentFilter


class KBService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.index = IndexService(db)
        self.documents = DocumentRepository(db)
        self.chunks = ChunkRepository()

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
        await self.index.upload(doc_id, owner_id, title, source, raw if raw is not None else content.encode(), pieces)
        return {"id": doc_id, "title": title, "chunks": len(pieces)}

    async def get_document(self, document_id: str) -> dict | None:
        async with transaction(self.db):
            result = await self.documents.find(document_id)
        if not result or result[1].state != "ready":
            return None
        doc, index = result
        records = await self.chunks.read(index)
        return {
            "id": doc.id, "title": doc.title, "source": doc.source, "created_at": doc.created_at,
            "chunks": [{"seq": row["seq"], "content": row["content"]} for row in records],
        }

    async def list_titles(self, limit: int = 50) -> list[str]:
        """向主 Agent 提供已发布文档的标题。"""
        return await self.documents.titles(limit=limit)

    async def list_documents(self) -> list[dict]:
        return [dict(row) for row in await self.documents.documents()]

    async def delete_document(self, document_id: str) -> None:
        await self.index.delete(document_id)

    async def search(self, query: str, top_k: int, *, document: DocumentFilter | None = None) -> dict:
        hits = await get_retriever(document=document).search(query, top_k)
        return {"query": query, "hits": hits}


async def reindex_embeddings(factory: async_sessionmaker[AsyncSession],
                             batch_size: int = 16) -> AsyncIterator[tuple[int, int]]:
    """补齐缺少的向量。按批提交进度，模型调用期间不占用连接。"""
    async with factory() as db:
        async for step in IndexService(db).reindex(batch_size):
            yield step

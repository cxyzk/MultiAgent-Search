"""知识库持久化。调用方控制事务和会话的生命周期。"""
from collections.abc import Sequence

from sqlalchemy import RowMapping, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Chunk, Document


class KBRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def add_document(
        self, *, document_id: str, owner_id: int, title: str, source: str | None,
        chunks: Sequence[tuple[str, bytes | None]],
    ) -> None:
        self.db.add(Document(id=document_id, owner_id=owner_id, title=title, source=source))
        # 确保外键引用的文档先写入，分块仍在同一事务中。
        await self.db.flush()
        self.db.add_all(
            Chunk(document_id=document_id, seq=seq, content=text, embedding=embedding)
            for seq, (text, embedding) in enumerate(chunks)
        )

    async def get_document(self, document_id: str) -> Document | None:
        return await self.db.get(Document, document_id)

    async def list_chunks(self, document_id: str) -> Sequence[tuple[int, str]]:
        stmt = (
            select(Chunk.seq, Chunk.content)
            .where(Chunk.document_id == document_id)
            .order_by(Chunk.seq)
        )
        return (await self.db.execute(stmt)).tuples().all()

    async def list_titles(self, *, shared_only: bool, limit: int) -> list[str]:
        stmt = select(Document.title).order_by(Document.created_at.desc(), Document.id).limit(limit)
        if shared_only:
            stmt = stmt.where(Document.is_shared)
        return list(await self.db.scalars(stmt))

    async def list_documents(self) -> Sequence[RowMapping]:
        chunk_count = (
            select(func.count(Chunk.id))
            .where(Chunk.document_id == Document.id)
            .correlate(Document)
            .scalar_subquery()
        )
        stmt = (
            select(Document.id, Document.title, Document.source, Document.created_at,
                   Document.is_shared, chunk_count.label("chunk_count"))
            .order_by(Document.created_at.desc())
        )
        return (await self.db.execute(stmt)).mappings().all()

    async def delete_document(self, document_id: str) -> bool:
        # 分块由外键 ON DELETE CASCADE 清理。
        stmt = delete(Document).where(Document.id == document_id).returning(Document.id)
        return await self.db.scalar(stmt) is not None

    async def set_shared(self, document_id: str, shared: bool) -> bool:
        stmt = (
            update(Document).where(Document.id == document_id)
            .values(is_shared=shared).returning(Document.id)
        )
        return await self.db.scalar(stmt) is not None

    @staticmethod
    def _index_query(shared_only: bool):
        stmt = (
            select(Chunk.id, Chunk.document_id, Chunk.content, Document.title)
            .join(Document, Document.id == Chunk.document_id)
        )
        if shared_only:
            stmt = stmt.where(Document.is_shared)
        return stmt

    async def list_bm25_chunks(self, *, shared_only: bool) -> Sequence[tuple[int, str, str, str]]:
        """关键词索引不需要读取向量列。"""
        rows = await self.db.execute(self._index_query(shared_only))
        return rows.tuples().all()

    async def list_vector_chunks(
        self, *, shared_only: bool,
    ) -> Sequence[tuple[int, str, str, str, bytes]]:
        stmt = (
            self._index_query(shared_only)
            .add_columns(Chunk.embedding)
            .where(Chunk.embedding.is_not(None))
        )
        return (await self.db.execute(stmt)).tuples().all()

    async def missing_embeddings(self) -> Sequence[tuple[int, str, str]]:
        stmt = (
            select(Chunk.id, Chunk.content, Document.title)
            .join(Document, Document.id == Chunk.document_id)
            .where(Chunk.embedding.is_(None))
            .order_by(Chunk.id)
        )
        return (await self.db.execute(stmt)).tuples().all()

    async def set_embedding(self, chunk_id: int, blob: bytes) -> None:
        await self.db.execute(
            update(Chunk).where(Chunk.id == chunk_id, Chunk.embedding.is_(None)).values(embedding=blob)
        )

"""PostgreSQL 是文档发布、访问权限和恢复进度的唯一依据。"""
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Chunk, Document, DocumentIndex


class DocumentRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def reserve(self, doc_id, count, model, collection, *, document=None):
        if document is not None:
            self.db.add(Document(id=doc_id, **document))
            await self.db.flush()
        index = DocumentIndex(document_id=doc_id, state="pending", chunk_count=count, vector_count=0,
                              vector_model=model, vector_collection=collection, legacy=document is None)
        self.db.add(index)
        await self.db.flush()
        return index

    async def change(self, version, *, expected, **values):
        stmt = (update(DocumentIndex)
                .where(DocumentIndex.version == version, DocumentIndex.state.in_(expected))
                .values(**values).returning(DocumentIndex.version))
        return await self.db.scalar(stmt) is not None

    async def find(self, doc_id):
        return (await self.db.execute(
            select(Document, DocumentIndex).join(DocumentIndex).where(Document.id == doc_id)
            .execution_options(populate_existing=True)
        )).one_or_none()

    async def indexes(self, *states):
        stmt = select(DocumentIndex).where(DocumentIndex.state.in_(states)).order_by(DocumentIndex.version)
        return (await self.db.scalars(stmt)).all()

    @staticmethod
    def _published(*fields):
        return (select(*fields).select_from(Document).join(DocumentIndex)
                .where(DocumentIndex.state == "ready"))

    async def visible(self, *, shared_only, dense=False, model=None, collection=None):
        stmt = self._published(Document.id, DocumentIndex.version)
        if shared_only:
            stmt = stmt.where(Document.is_shared)
        if dense:
            stmt = stmt.where(DocumentIndex.vector_count == DocumentIndex.chunk_count,
                              DocumentIndex.vector_model == model, DocumentIndex.vector_collection == collection)
        return dict((await self.db.execute(stmt)).all())

    async def text_scope(self, *, shared_only):
        stmt = self._published(Document.id, DocumentIndex.version, DocumentIndex.chunk_count)
        if shared_only:
            stmt = stmt.where(Document.is_shared)
        rows = (await self.db.execute(stmt)).all()
        return {doc_id: version for doc_id, version, _ in rows}, sum(count for _, _, count in rows)

    async def titles(self, *, shared_only, limit):
        stmt = self._published(Document.title)
        if shared_only:
            stmt = stmt.where(Document.is_shared)
        return list(await self.db.scalars(stmt.order_by(Document.created_at.desc(), Document.id).limit(limit)))

    async def documents(self):
        stmt = self._published(Document.id, Document.title, Document.source, Document.created_at,
                               Document.is_shared, DocumentIndex.chunk_count).order_by(Document.created_at.desc())
        return (await self.db.execute(stmt)).mappings().all()

    async def share(self, doc_id, shared):
        published = select(DocumentIndex.document_id).where(DocumentIndex.state == "ready")
        stmt = (update(Document).where(Document.id == doc_id, Document.id.in_(published))
                .values(is_shared=shared).returning(Document.id))
        return await self.db.scalar(stmt) is not None

    async def finish_delete(self, version):
        target = select(DocumentIndex.document_id).where(
            DocumentIndex.version == version, DocumentIndex.state == "deleting",
        )
        await self.db.execute(delete(Document).where(Document.id.in_(target)))

    async def unmigrated(self):
        stmt = select(Document).where(~Document.id.in_(select(DocumentIndex.document_id)))
        return list(await self.db.scalars(stmt))

    async def legacy_chunks(self, doc_id):
        stmt = select(Chunk.id, Chunk.content).where(Chunk.document_id == doc_id).order_by(Chunk.seq)
        return (await self.db.execute(stmt)).all()

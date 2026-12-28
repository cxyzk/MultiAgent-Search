"""PostgreSQL 是文档发布状态和恢复进度的唯一依据。"""
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Document, DocumentIndex
from ..schemas import DocumentFilter


class DocumentRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def reserve(self, doc_id, count, model, collection, *, document):
        self.db.add(Document(id=doc_id, **document))
        await self.db.flush()
        index = DocumentIndex(document_id=doc_id, state="pending", chunk_count=count, vector_count=0,
                              vector_model=model, vector_collection=collection)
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
    def _published(*fields, document: DocumentFilter | None = None):
        stmt = (select(*fields).select_from(Document).join(DocumentIndex)
                .where(DocumentIndex.state == "ready"))
        if document and document.document_id:
            stmt = stmt.where(Document.id == document.document_id)
        if document and document.title:
            stmt = stmt.where(Document.title == document.title)
        return stmt

    async def visible(self, *, dense=False, model=None, collection=None, document=None):
        stmt = self._published(Document.id, DocumentIndex.version, document=document)
        if dense:
            stmt = stmt.where(DocumentIndex.vector_count == DocumentIndex.chunk_count,
                              DocumentIndex.vector_model == model, DocumentIndex.vector_collection == collection)
        return dict((await self.db.execute(stmt)).all())

    async def text_scope(self, document=None):
        stmt = self._published(Document.id, DocumentIndex.version, DocumentIndex.chunk_count, document=document)
        rows = (await self.db.execute(stmt)).all()
        return {doc_id: version for doc_id, version, _ in rows}, sum(count for _, _, count in rows)

    async def titles(self, *, limit):
        stmt = self._published(Document.title)
        return list(await self.db.scalars(stmt.order_by(Document.created_at.desc(), Document.id).limit(limit)))

    async def documents(self):
        stmt = self._published(Document.id, Document.title, Document.source, Document.created_at,
                               DocumentIndex.chunk_count).order_by(Document.created_at.desc())
        return (await self.db.execute(stmt)).mappings().all()

    async def finish_delete(self, version):
        target = select(DocumentIndex.document_id).where(
            DocumentIndex.version == version, DocumentIndex.state == "deleting",
        )
        await self.db.execute(delete(Document).where(Document.id.in_(target)))

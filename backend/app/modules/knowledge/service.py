"""知识库业务：文档入库（切分 + 向量化 + 落库）、列表、删除。

构造时注入本请求的 AsyncSession，方法内统一用 self.db；事务节奏保持不变
（add_document 里 flush → 加 chunks → commit 的顺序不能拆）。
"""
import logging
import uuid

import numpy as np
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Document, Chunk
from app.core.context import current_user, admin_scope
from .chunker import split_text
from .retrieval.embedding import embed, embedding_enabled
from .retrieval.embedding_retriever import embedding_retriever
from .retrieval.retriever import bm25_retriever

logger = logging.getLogger(__name__)


class KBService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def add_document(self, title: str, content: str,
                           source: str | None = None) -> dict:
        """切分并入库，返回 {id, title, chunks}"""
        doc_id = uuid.uuid4().hex
        self.db.add(Document(owner_id=current_user.get().id, id=doc_id, title=title, source=source))
        #确定插入顺序的正确性
        await self.db.flush()
        pieces = split_text(content)

        # 向量化：配了 embedding key 才做；失败降级为纯 BM25，不阻塞入库
        vectors: list[list[float]] = []
        if embedding_enabled():
            try:
                # 文本构造与重建脚本保持一致：标题 + 正文
                vectors = await embed([f"{title}\n{piece}" for piece in pieces])
            except Exception as e:
                logger.warning("embedding 失败，降级为纯 BM25: %s", e)

        for seq, piece in enumerate(pieces):
            blob = (np.asarray(vectors[seq], dtype=np.float32).tobytes()
                    if vectors else None)
            self.db.add(Chunk(document_id=doc_id, seq=seq, content=piece, embedding=blob))

        await self.db.commit()
        bm25_retriever.mark_dirty()          # ★ 通知检索器：索引该重建了
        embedding_retriever.mark_dirty()     # ★ 向量索引也一起重建
        return {"id": doc_id, "title": title, "chunks": len(pieces)}

    async def get_document(self, document_id: str) -> dict | None:
        """文档详情 + 全部 chunk（用于查看切分效果）"""
        doc = await self.db.get(Document, document_id)
        if doc is None:
            return None
        rows = (await self.db.execute(
            select(Chunk.seq, Chunk.content)
            .where(Chunk.document_id == document_id)
            .order_by(Chunk.seq)
        )).all()
        return {
            "id": doc.id, "title": doc.title, "source": doc.source,
            "created_at": doc.created_at,
            "chunks": [{"seq": s, "content": c} for s, c in rows],
        }

    async def list_titles(self, limit: int = 50) -> list[str]:
        """文档标题清单：喂给主 agent 判断"这个问题属不属于知识库的主题"。"""
        rows = (await self.db.execute(
            select(Document.title).where(True if admin_scope() else Document.is_shared)
            .order_by(Document.created_at.desc(), Document.id).limit(limit)
        )).scalars().all()
        return list(rows)

    async def list_documents(self) -> list[dict]:
        chunk_count = (
            select(func.count(Chunk.id))
            .where(Chunk.document_id == Document.id)
            .correlate(Document)
            .scalar_subquery()
        )
        stmt = (select(Document.id, Document.title, Document.source,
                       Document.created_at, Document.is_shared, chunk_count)
                .order_by(Document.created_at.desc()))
        rows = (await self.db.execute(stmt)).all()
        return [{"id": i, "title": t, "source": s, "created_at": c, "is_shared": shared, "chunk_count": n}
                for i, t, s, c, shared, n in rows]

    async def delete_document(self, document_id: str) -> None:
        row = await self.db.get(Document, document_id)
        if row is not None:
            await self.db.delete(row)             # chunks 靠 CASCADE 一并清掉
            await self.db.commit()
            bm25_retriever.mark_dirty()
            embedding_retriever.mark_dirty()

    async def share(self, document_id: str, shared: bool) -> bool:
        row = await self.db.get(Document, document_id)
        if not row:
            return False
        row.is_shared = shared
        await self.db.commit()
        return True

"""同步发布文本。向量构建可降级，遗留任务可由维护命令重试。"""
import asyncio
import json
import logging
import math
from contextlib import asynccontextmanager
from hashlib import sha256

from filelock import AsyncFileLock, Timeout

from app.core.config import settings
from app.db.milvus import IndexUnavailable
from app.db.session import transaction
from .repositories.chunk import ChunkRepository
from .repositories.document import DocumentRepository
from .retrieval import embedding

logger = logging.getLogger(__name__)
STRIDE = 1 << 22
INT32_END = 1 << 31


class InvalidDocument(Exception):
    pass


def _directory(doc_id):
    # 文件路径不采用上传文件名，兼容历史文档的非 UUID 主键。
    return settings.kb_data_dir / sha256(doc_id.encode()).hexdigest()


@asynccontextmanager
async def _document_lock(doc_id):
    directory = _directory(doc_id)
    directory.parent.mkdir(parents=True, exist_ok=True)
    try:
        async with AsyncFileLock(directory.with_suffix(".lock"), timeout=30):
            yield
    except Timeout as exc:
        raise IndexUnavailable("文档正在处理，请稍后重试") from exc


def _archive(doc_id, raw, pieces):
    directory = _directory(doc_id)
    directory.mkdir(parents=True, exist_ok=True)
    if raw is not None:
        (directory / "original").write_bytes(raw)
    temp = directory / "chunks.tmp"
    temp.write_text(json.dumps(pieces, ensure_ascii=False), encoding="utf8")
    temp.replace(directory / "chunks.json")


def _clear(doc_id):
    directory = _directory(doc_id)
    for name in ("original", "chunks.json", "chunks.tmp"):
        (directory / name).unlink(missing_ok=True)
    if directory.exists():
        directory.rmdir()


def _text_rows(index, title, pieces):
    base = INT32_END + index.version * STRIDE
    if len(pieces) >= STRIDE or base + len(pieces) >= 2**53:
        raise InvalidDocument("切片 ID 超出可用范围")
    return [
        dict(chunk_id=old_id if old_id is not None else base + seq, document_id=index.document_id,
             version=index.version, title=title, content=text, seq=seq,
             search_text="\n".join([title, title, title, text]))
        for seq, (old_id, text) in enumerate(pieces)
    ]


async def encode(texts):
    vectors = await embedding.embed(texts)
    if len(vectors) != len(texts) or any(
        len(v) != settings.embedding_dim or not all(map(math.isfinite, v)) for v in vectors
    ):
        raise ValueError("Embedding 数量或维度与集合不匹配")
    return vectors


class IndexService:
    def __init__(self, db):
        self.db = db
        self.catalog = DocumentRepository(db)
        self.chunks = ChunkRepository()

    async def upload(self, doc_id, owner_id, title, source, raw, texts):
        async with _document_lock(doc_id):
            document = dict(owner_id=owner_id, title=title, source=source)
            await self._reserve(doc_id, title, [(None, text) for text in texts], raw, document)

    async def _reserve(self, doc_id, title, pieces, raw=None, document=None):
        if not pieces:
            raise InvalidDocument("没有可索引的正文")
        if len(title) > 256 or any(len(("\n".join([title] * 3 + [text])).encode()) > 65535
                                   for _, text in pieces):
            raise InvalidDocument("标题或单个切片过长")
        await asyncio.to_thread(_archive, doc_id, raw, pieces)
        try:
            async with transaction(self.db):
                index = await self.catalog.reserve(
                    doc_id, len(pieces), settings.embedding_model, settings.milvus_vector_collection,
                    document=document,
                )
        except Exception:
            await asyncio.to_thread(_clear, doc_id)
            raise
        await self._publish(index, title, pieces)

    async def _publish(self, index, title, pieces):
        rows = _text_rows(index, title, pieces)
        try:
            await self.chunks.put_text(rows)
            saved = await self.chunks.read(index)
            if [(r["chunk_id"], r["content"]) for r in saved] != [(r["chunk_id"], r["content"]) for r in rows]:
                raise IndexUnavailable("索引内容校验失败")
        except Exception:
            async with transaction(self.db):
                await self.catalog.change(index.version, expected=["pending", "failed"], state="failed")
            raise
        # 先确认正文完整，向量失败时仍可发布 BM25。
        count = 0
        if embedding.embedding_enabled():
            try:
                count = await self._vectors(index, rows, 0, embedding.BATCH_SIZE)
            except Exception as exc:
                logger.warning("文档 %s 暂用 BM25，待补建向量 (%s)", index.document_id, type(exc).__name__)
        async with transaction(self.db):
            if not await self.catalog.change(index.version, expected=["pending", "failed"],
                                             state="ready", vector_count=count,
                                             vector_model=settings.embedding_model,
                                             vector_collection=settings.milvus_vector_collection):
                raise IndexUnavailable("文档版本已变化")

    async def _vectors(self, index, rows, start, batch_size):
        for pos in range(start, len(rows), batch_size):
            batch = rows[pos:pos + batch_size]
            vectors = await encode([f"{r['title']}\n{r['content']}" for r in batch])
            await self.chunks.put_vectors(batch, vectors)
            if index.state == "ready":
                async with transaction(self.db):
                    if not await self.catalog.change(
                        index.version, expected=["ready"], vector_count=pos + len(batch),
                        vector_model=settings.embedding_model, vector_collection=settings.milvus_vector_collection,
                    ):
                        raise IndexUnavailable("文档已下线")
        return len(rows)

    async def delete(self, doc_id):
        async with _document_lock(doc_id):
            async with transaction(self.db):
                result = await self.catalog.find(doc_id)
                if not result:
                    return
                _, index = result
                await self.catalog.change(index.version, expected=["pending", "failed", "ready"], state="deleting")
            await self._cleanup(index)

    async def _cleanup(self, index):
        await self.chunks.delete(index)
        await asyncio.to_thread(_clear, index.document_id)
        async with transaction(self.db):
            await self.catalog.finish_delete(index.version)

    async def migrate(self):
        async with transaction(self.db):
            documents = await self.catalog.unmigrated()
        for doc in documents:
            async with _document_lock(doc.id):
                async with transaction(self.db):
                    if await self.catalog.find(doc.id):
                        continue
                    rows = await self.catalog.legacy_chunks(doc.id)
                await self._reserve(doc.id, doc.title, [(r.id, r.content) for r in rows])
        return len(documents)

    async def recover(self):
        async with transaction(self.db):
            jobs = await self.catalog.indexes("failed", "pending", "deleting")
        for job in jobs:
            async with _document_lock(job.document_id):
                async with transaction(self.db):
                    result = await self.catalog.find(job.document_id)
                if not result:
                    continue
                doc, index = result
                if index.state == "deleting":
                    await self._cleanup(index)
                elif index.state in ("pending", "failed"):
                    path = _directory(doc.id) / "chunks.json"
                    pieces = json.loads(await asyncio.to_thread(path.read_text, encoding="utf8"))
                    await self._publish(index, doc.title, pieces)
        return len(jobs)

    async def reindex(self, batch_size):
        async with transaction(self.db):
            jobs = await self.catalog.indexes("ready")

        def completed(job):
            if job.vector_collection != settings.milvus_vector_collection:
                return 0
            if job.vector_count and job.vector_model != settings.embedding_model:
                raise ValueError("更换模型请配置新的 MILVUS_VECTOR_COLLECTION")
            return job.vector_count

        total = sum(job.chunk_count - completed(job) for job in jobs)
        yield 0, total
        done = 0
        for job in jobs:
            async with _document_lock(job.document_id):
                async with transaction(self.db):
                    result = await self.catalog.find(job.document_id)
                if not result or result[1].state != "ready":
                    continue
                index = result[1]
                start = completed(index)
                if start == index.chunk_count:
                    continue
                rows = await self.chunks.read(index)
                await self._vectors(index, rows, start, batch_size)
                done += len(rows) - start
                yield done, total

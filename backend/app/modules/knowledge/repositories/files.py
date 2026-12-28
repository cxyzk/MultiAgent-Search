"""知识库原始文件、切片快照和文档锁的本地存储。"""
import json
from contextlib import asynccontextmanager
from hashlib import sha256

from filelock import AsyncFileLock, Timeout

from app.core.config import settings
from app.db.milvus import IndexUnavailable


def directory(doc_id):
    # 文件路径不采用上传文件名，兼容历史文档的非 UUID 主键。
    return settings.kb_data_dir / sha256(doc_id.encode()).hexdigest()


@asynccontextmanager
async def lock(doc_id):
    path = directory(doc_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        async with AsyncFileLock(path.with_suffix(".lock"), timeout=30):
            yield
    except Timeout as exc:
        raise IndexUnavailable("文档正在处理，请稍后重试") from exc


def archive(doc_id, raw, pieces):
    path = directory(doc_id)
    path.mkdir(parents=True, exist_ok=True)
    (path / "original").write_bytes(raw)
    temp = path / "chunks.tmp"
    temp.write_text(json.dumps(pieces, ensure_ascii=False), encoding="utf8")
    temp.replace(path / "chunks.json")


def clear(doc_id):
    path = directory(doc_id)
    for name in ("original", "chunks.json", "chunks.tmp"):
        (path / name).unlink(missing_ok=True)
    if path.exists():
        path.rmdir()


def read_chunks(doc_id):
    path = directory(doc_id) / "chunks.json"
    return json.loads(path.read_text(encoding="utf8"))

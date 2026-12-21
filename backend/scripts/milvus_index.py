"""维护本机知识库。迁移使用原有 chunk_id，保留原始 PostgreSQL 切片。"""
import argparse
import asyncio
from collections import Counter

from app.core.config import settings
from app.db.milvus import milvus
from app.db.session import SessionLocal, engine
from app.modules.knowledge.indexing import IndexService


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("status", "migrate", "recover"))
    args = parser.parse_args()
    try:
        await milvus.start()
        async with SessionLocal() as db:
            service = IndexService(db)
            if args.action == "migrate":
                print("迁移文档数", await service.migrate())
            elif args.action == "recover":
                print("处理遗留任务数", await service.recover())
            jobs = await service.catalog.indexes("pending", "ready", "failed", "deleting")
            remaining = await service.catalog.unmigrated()
            print("当前后端", settings.kb_backend)
            print("Milvus", settings.milvus_uri, settings.milvus_text_collection, settings.milvus_vector_collection)
            print("文档状态", dict(Counter(j.state for j in jobs)), "未迁移文档数", len(remaining))
            print("已发布切片数", sum(j.chunk_count for j in jobs if j.state == "ready"),
                  "已记录向量数", sum(j.vector_count for j in jobs if j.state == "ready"))
    finally:
        await milvus.close()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())

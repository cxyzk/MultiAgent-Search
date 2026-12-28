"""给 Milvus 存量切片补建向量（首次启用向量检索时跑一次）。

用法：cd backend && python -m scripts.reindex_embeddings
"""
import asyncio

from app.db.milvus import milvus
from app.db.session import SessionLocal, engine
from app.modules.knowledge.retrieval.embedding import embedding_enabled
from app.modules.knowledge.services.knowledge import reindex_embeddings


async def main() -> None:
    if not embedding_enabled():
        raise SystemExit("未配置 EMBEDDING_API_KEY，无法重建向量索引")

    try:
        async for done, total in reindex_embeddings(SessionLocal):
            if not total:
                print("没有需要重建的 chunk")
                return
            if not done:
                print(f"待重建 {total} 个 chunk ...")
            else:
                print(f"  {done}/{total}")
        print("完成")
    finally:
        await milvus.close()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine, AsyncSession
from app.core.config import settings


engine = create_async_engine(settings.db_url, pool_pre_ping=True)

SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def get_db() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        yield session


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """注入「开 session 的能力」，而不是某个已经开好的 session。

    后台任务（比如 chat 的 TaskRunner）要活过 HTTP 响应，只能用工厂自己圈事务边界。
    留成依赖而不是让 service 直接 import SessionLocal，是为了测试能整体替换。
    """
    return SessionLocal


@asynccontextmanager
async def transaction(db: AsyncSession) -> AsyncIterator[None]:
    """由最外层业务操作提交或回滚，兼容前置查询自动开启的事务。不可嵌套。"""
    try:
        yield
        await db.commit()
    except BaseException:
        await db.rollback()
        raise

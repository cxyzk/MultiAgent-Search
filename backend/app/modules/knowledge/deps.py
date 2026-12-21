"""请求级依赖。FastAPI 缓存 get_db，使业务层和仓储共享同一会话。"""
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from .repository import KBRepository
from .service import KBService


def get_kb_repository(db: AsyncSession = Depends(get_db)) -> KBRepository:
    return KBRepository(db)


def get_kb_service(
    db: AsyncSession = Depends(get_db),
    repo: KBRepository = Depends(get_kb_repository),
) -> KBService:
    return KBService(db, repo)


KBServiceDep = Annotated[KBService, Depends(get_kb_service)]

"""请求级依赖。FastAPI 缓存 get_db，使业务层和仓储共享同一会话。"""
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from .services.knowledge import KBService


def get_kb_service(db: AsyncSession = Depends(get_db)) -> KBService:
    return KBService(db)


KBServiceDep = Annotated[KBService, Depends(get_kb_service)]

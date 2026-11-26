"""知识库模块的依赖装配：只放本模块自己的 service 工厂。

全局共享的 get_db / get_session_factory 留在 app/service/deps.py，
这里只负责把 db 包成 KBService。
"""
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from .service import KBService


def get_kb_service(db: AsyncSession = Depends(get_db)) -> KBService:
    return KBService(db)


KBServiceDep = Annotated[KBService, Depends(get_kb_service)]

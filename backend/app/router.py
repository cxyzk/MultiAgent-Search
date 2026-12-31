"""API 注册表：把各模块的 router 拼起来。

这里只做「前缀 + tag」的装配，不含任何业务逻辑。
新增模块时来这儿加一行 include_router 就行。
"""
from fastapi import APIRouter, Depends
from app.modules.auth.router import admin_router as admin_users_router, router as auth_router
from app.modules.auth.deps import check_write, require_admin, require_user
from app.modules.chat.deps import check_session

from app.core.favicon import router as favicon_router
from app.modules.chat.router import router as chat_router
from app.modules.knowledge.router import router as knowledge_router
from app.modules.memory.router import router as memory_router
from app.modules.skill.router import router as skill_router

api_router = APIRouter(dependencies=[Depends(check_write)])
api_router.include_router(auth_router, prefix="/auth", tags=["auth"])
api_router.include_router(admin_users_router, prefix="/admin", dependencies=[Depends(require_admin)], tags=["admin"])

api_router.include_router(chat_router, dependencies=[Depends(check_session)])
api_router.include_router(favicon_router)
# /kb 前缀在这里统一加，knowledge 模块内部的路由只写相对路径
api_router.include_router(knowledge_router, dependencies=[Depends(require_admin)], prefix="/kb", tags=["knowledge"])
api_router.include_router(memory_router, dependencies=[Depends(require_user)], prefix="/memories", tags=["memory"])
api_router.include_router(skill_router, dependencies=[Depends(require_user)], tags=["skill"])

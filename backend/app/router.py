"""API 注册表：把各模块的 router 拼起来。

这里只做「前缀 + tag」的装配，不含任何业务逻辑。
新增模块时来这儿加一行 include_router 就行。
"""
from fastapi import APIRouter

from app.modules.chat.router import router as chat_router
from app.modules.chat.session_router import router as session_router
from app.modules.knowledge.router import router as knowledge_router
from app.modules.skill.router import router as skill_router

api_router = APIRouter()

api_router.include_router(chat_router, tags=["chat"])
api_router.include_router(session_router, tags=["session"])
# /kb 前缀在这里统一加，knowledge 模块内部的路由只写相对路径
api_router.include_router(knowledge_router, prefix="/kb", tags=["knowledge"])
api_router.include_router(skill_router, tags=["skill"])

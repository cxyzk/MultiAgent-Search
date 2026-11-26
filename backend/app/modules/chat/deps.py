"""对话模块的依赖装配。

注意两种口径：
- SessionService / TaskService  → 构造时传本请求的 db（请求级）
- TaskRunner                    → 构造时传 session 工厂（要活过 HTTP 响应）
"""
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.session import get_db, get_session_factory
from .service import SessionService, TaskRunner, TaskService


def get_session_service(db: AsyncSession = Depends(get_db)) -> SessionService:
    return SessionService(db)


def get_task_service(db: AsyncSession = Depends(get_db)) -> TaskService:
    return TaskService(db)


def get_task_runner(
    factory: async_sessionmaker[AsyncSession] = Depends(get_session_factory),
) -> TaskRunner:
    return TaskRunner(factory)


# endpoint 签名里直接用的别名，省掉每处重复写 Depends(...)
SessionServiceDep = Annotated[SessionService, Depends(get_session_service)]
TaskServiceDep = Annotated[TaskService, Depends(get_task_service)]
TaskRunnerDep = Annotated[TaskRunner, Depends(get_task_runner)]
# 这个别名特意用 db_ 前缀：endpoint 里经常同时出现 req.session_id（对话），
# 两个 session 同框时靠前缀区分。工厂函数本身仍叫 session_factory，是 SQLAlchemy 术语。
DbFactoryDep = Annotated[async_sessionmaker[AsyncSession], Depends(get_session_factory)]

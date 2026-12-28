"""请求级服务复用 get_db，后台任务和 SSE 权限校验使用短会话。"""
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.session import get_db, get_session_factory
from app.modules.auth.deps import CurrentUserDep
from .services.session import SessionService
from .services.task_manager import TaskManager
from .services.task import TaskService

DbFactoryDep = Annotated[async_sessionmaker[AsyncSession], Depends(get_session_factory)]


def get_session_service(db: AsyncSession = Depends(get_db)) -> SessionService:
    return SessionService(db)


def get_task_service(db: AsyncSession = Depends(get_db)) -> TaskService:
    return TaskService(db)


def get_task_manager(factory: DbFactoryDep) -> TaskManager:
    return TaskManager(factory)


async def check_session(request: Request, factory: DbFactoryDep, _user: CurrentUserDep):
    session_id = request.path_params.get("session_id")
    if session_id:
        async with factory() as db:
            if not await SessionService(db).exists(session_id):
                raise HTTPException(404, "会话不存在")


SessionServiceDep = Annotated[SessionService, Depends(get_session_service)]
TaskServiceDep = Annotated[TaskService, Depends(get_task_service)]
TaskManagerDep = Annotated[TaskManager, Depends(get_task_manager)]

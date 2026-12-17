from fastapi import APIRouter, HTTPException

from app.core.schemas import OkResponse
from .deps import SessionServiceDep, TaskServiceDep
from .schemas import RenameBody, RenameResponse, SessionItem, SessionMessage, TaskItem, TaskTrace


router = APIRouter()

# 列出所有的会话
@router.get("/session", response_model=list[SessionItem])
async def list_sessions(svc: SessionServiceDep):
    return await svc.list_sessions()

# 列出指定会话的所有消息
@router.get(
    "/session/{session_id}/messages",
    response_model=list[SessionMessage],
    response_model_exclude_unset=True,
)
async def list_messages(session_id: str, svc: SessionServiceDep):
    return await svc.list_messages(session_id)


#删除指定的会话
@router.delete("/session/{session_id}", response_model=OkResponse)
async def delete_session(session_id: str, svc: SessionServiceDep):
    await svc.delete_session(session_id)
    return {"ok": True}


@router.patch("/session/{session_id}")
async def rename_session(session_id: str, body: RenameBody, svc: SessionServiceDep) -> RenameResponse:
    """重命名会话并返回实际保存的标题。"""
    title = await svc.rename_session(session_id, body.title)
    if title is None:
        raise HTTPException(404, "会话不存在")
    return RenameResponse(ok=True, title=title)

@router.get("/session/{session_id}/tasks", response_model=list[TaskItem])
async def list_tasks(session_id: str, svc: TaskServiceDep):
    return await svc.list_tasks(session_id)


@router.get(
    "/session/{session_id}/tasks/{task_id}/trace",
    response_model=TaskTrace,
    response_model_exclude_unset=True,
)
async def get_task_trace(session_id: str, task_id: str, svc: TaskServiceDep):
    trace = await svc.get_trace(session_id, task_id)
    if trace is None:
        raise HTTPException(404, "任务不存在")
    return trace

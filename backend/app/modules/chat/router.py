from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.core.schemas import OkResponse
from app.modules.auth.deps import AuthServiceDep, read_token
from .deps import SessionServiceDep, TaskManagerDep, TaskServiceDep
from .schemas import (
    MessagePage, RenameBody, RenameResponse, RetryRequest, SessionItem,
    StopTaskResponse, TaskItem, TaskRequest, TaskResponse, TaskTrace,
)
from .services.runner import RetryConflict
from .services.session import SessionNotFound
from .services.sse import sse_service
from .services.task_manager import SessionBusy, TaskNotFound

router = APIRouter()


def read_timezone(request: Request) -> str | None:
    value = (request.headers.get("X-Timezone") or "").strip()
    if not value:
        return None
    if len(value) > 64:
        raise HTTPException(422, "未知时区")
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise HTTPException(422, "未知时区") from exc
    return value


@router.post("/task", tags=["chat"])
async def create_task(req: TaskRequest, request: Request, manager: TaskManagerDep) -> TaskResponse:
    """提交提问并返回任务和会话 ID。后台生成进度由会话的 SSE 接口推送。"""
    try:
        return await manager.start(req.model_copy(update={"timezone": read_timezone(request)}))
    except SessionNotFound as exc:
        raise HTTPException(404, "会话不存在") from exc
    except SessionBusy as exc:
        raise HTTPException(409, "当前会话正在生成回答") from exc


@router.post("/session/{session_id}/tasks/{last_id}/retry", tags=["chat"])
async def retry_task(session_id: str, last_id: str, request: Request, manager: TaskManagerDep) -> TaskResponse:
    """仅允许对当前会话最后一次失败或意外中断的任务原地重新生成。"""
    try:
        return await manager.start(RetryRequest(session_id, last_id, read_timezone(request)))
    except SessionNotFound as exc:
        raise HTTPException(404, "会话不存在") from exc
    except SessionBusy as exc:
        raise HTTPException(409, "当前会话正在生成回答") from exc
    except RetryConflict as exc:
        raise HTTPException(409, "当前任务已更新或不可重试") from exc


@router.post("/session/{session_id}/tasks/{task_id}/stop", tags=["chat"])
async def stop_task(session_id: str, task_id: str, manager: TaskManagerDep) -> StopTaskResponse:
    try:
        return await manager.stop(session_id, task_id)
    except TaskNotFound as exc:
        raise HTTPException(404, "任务不存在") from exc


@router.get(
    "/events/{session_id}",
    tags=["chat"],
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def sse_endpoint(request: Request, session_id: str, auth: AuthServiceDep, first_task: str | None = None):
    claims = read_token(request)
    return StreamingResponse(
        sse_service.authorized_events(session_id, auth, claims, first_task),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",   # 将来 nginx 部署时禁缓冲，事件才实时到达
        },
    )


session_router = APIRouter(tags=["session"])

# 列出所有的会话
@session_router.get("/session", response_model=list[SessionItem])
async def list_sessions(svc: SessionServiceDep):
    return await svc.list_sessions()

# 列出指定会话的所有消息
@session_router.get(
    "/session/{session_id}/messages",
    response_model=MessagePage,
    response_model_exclude_unset=True,
)
async def list_messages(session_id: str, svc: SessionServiceDep,
                        before: int | None = Query(None, ge=1),
                        limit: int = Query(20, ge=1, le=50)):
    """按游标返回最近一页可见消息。before 为上一页最早一条消息的 ID。"""
    return await svc.list_messages(session_id, before=before, limit=limit)


#删除指定的会话
@session_router.delete("/session/{session_id}", response_model=OkResponse)
async def delete_session(session_id: str, svc: SessionServiceDep):
    await svc.delete_session(session_id)
    return {"ok": True}


@session_router.patch("/session/{session_id}")
async def rename_session(session_id: str, body: RenameBody, svc: SessionServiceDep) -> RenameResponse:
    """重命名会话并返回实际保存的标题。"""
    title = await svc.rename_session(session_id, body.title)
    if title is None:
        raise HTTPException(404, "会话不存在")
    return RenameResponse(ok=True, title=title)

@session_router.get("/session/{session_id}/tasks", response_model=list[TaskItem])
async def list_tasks(session_id: str, svc: TaskServiceDep):
    return await svc.list_tasks(session_id)


@session_router.get(
    "/session/{session_id}/tasks/{task_id}/trace",
    response_model=TaskTrace,
    response_model_exclude_unset=True,
)
async def get_task_trace(session_id: str, task_id: str, svc: TaskServiceDep):
    trace = await svc.get_trace(session_id, task_id)
    if trace is None:
        raise HTTPException(404, "任务不存在")
    return trace

router.include_router(session_router)

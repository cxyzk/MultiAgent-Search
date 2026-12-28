from contextlib import aclosing
from time import monotonic

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from app.modules.auth.deps import AuthServiceDep, read_token
from .deps import TaskManagerDep
from .schemas import StopTaskResponse, TaskRequest, TaskResponse
from .service import RetryConflict
from .session_service import SessionNotFound
from .sse import sse_service
from .task_manager import RetryRequest, SessionBusy, TaskNotFound

router = APIRouter()


@router.post("/task")
async def create_task(req: TaskRequest, manager: TaskManagerDep) -> TaskResponse:
    """提交提问并返回任务和会话 ID。后台生成进度由会话的 SSE 接口推送。"""
    try:
        return await manager.start(req)
    except SessionNotFound as exc:
        raise HTTPException(404, "会话不存在") from exc
    except SessionBusy as exc:
        raise HTTPException(409, "当前会话正在生成回答") from exc


@router.post("/session/{session_id}/tasks/{last_id}/retry")
async def retry_task(session_id: str, last_id: str, manager: TaskManagerDep) -> TaskResponse:
    """仅允许对当前会话最后一次失败或意外中断的任务原地重新生成。"""
    try:
        return await manager.start(RetryRequest(session_id, last_id))
    except SessionNotFound as exc:
        raise HTTPException(404, "会话不存在") from exc
    except SessionBusy as exc:
        raise HTTPException(409, "当前会话正在生成回答") from exc
    except RetryConflict as exc:
        raise HTTPException(409, "当前任务已更新或不可重试") from exc


@router.post("/session/{session_id}/tasks/{task_id}/stop")
async def stop_task(session_id: str, task_id: str, manager: TaskManagerDep) -> StopTaskResponse:
    try:
        return await manager.stop(session_id, task_id)
    except TaskNotFound as exc:
        raise HTTPException(404, "任务不存在") from exc


@router.get(
    "/events/{session_id}",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def sse_endpoint(request: Request, session_id: str, auth: AuthServiceDep, first_task: str | None = None):
    claims = read_token(request)

    async def authorized_events():
        check_at = monotonic() + 2
        async with aclosing(sse_service.generate(session_id, first_task)) as stream:
            async for event in stream:
                if monotonic() >= check_at:
                    if not await auth.lookup(claims):
                        yield "event: expired\ndata: {}\n\n"
                        return
                    check_at = monotonic() + 2
                yield event

    return StreamingResponse(
        authorized_events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",   # 将来 nginx 部署时禁缓冲，事件才实时到达
        },
    )

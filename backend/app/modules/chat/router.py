from fastapi import APIRouter, HTTPException, Request
from app.modules.auth.router import read_token, lookup
from app.core.context import current_user
import asyncio,uuid
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app.db.models import Task
from .deps import DbFactoryDep, TaskRunnerDep
from .schemas import StopTaskResponse, TaskRequest, TaskResponse
from .service import SessionService, SessionNotFound, TaskControl
from .sse import sse_service


router = APIRouter()
# 与 SSE 一样，当前为单进程部署。
_active: dict[str, TaskControl] = {}


@router.post("/task")
async def create_task(req: TaskRequest, runner: TaskRunnerDep,
                      db_factory: DbFactoryDep) -> TaskResponse:
    '''
    这里的依赖注入口径和普通接口不同，别照搬：
    - runner 注入的是 session 工厂，它要活过 HTTP 响应，不能用请求级 session
    - on_message 每条消息单独开一次短事务，同理不能用请求级 session
    - 参数名用 db_factory 而不是 session_factory：同一个函数里已经有一个
      req.session_id（对话），别让两个 session 混在一起
    '''
    new_session = req.session_id is None
    session_id = req.session_id or str(uuid.uuid4())
    req.session_id = session_id
    if req.session_id in _active and not new_session:
        from app.db.models import Session
        async with db_factory() as db:
            if not await db.scalar(select(Session.id).where(Session.id == session_id, Session.owner_id == current_user.get().id)):
                raise HTTPException(404, '会话不存在')
        raise HTTPException(409, "当前会话正在生成回答")
    task_id = uuid.uuid4().hex
    control = TaskControl(task_id)
    _active[req.session_id] = control
    try:
        history = await runner.prepare(req, task_id, new_session=new_session)
    except SessionNotFound as exc:
        _active.pop(req.session_id, None)
        raise HTTPException(404, "会话不存在") from exc
    except BaseException:
        _active.pop(req.session_id, None)
        raise
    if new_session:
        sse_service.buffer_first_turn(req.session_id, task_id)

    # session_id 和 task_id 通过闭包"带进"agent 深处，不用改 run_agent 的签名
    async def on_progress(payload: dict) -> None:
        #这里的payload通过解包再加入这个task_id
        await sse_service.push(req.session_id, {**payload, "task_id": task_id})

    async def on_token(delta: str) -> None:
        # 直播：文本增量立刻推送，不等汇总
        await sse_service.push(req.session_id, {"type": "token", "task_id": task_id, "delta": delta})

    async def on_reasoning(delta: str) -> None:
        # 思考过程单独推（reasoning_content），前端折叠展示，不和正文混在一起
        await sse_service.push(req.session_id, {"type": "reasoning", "task_id": task_id, "delta": delta})

    # 主图消息落库钩子，子图的展示轨迹由 TaskRunner 单独保存。
    async def on_message(msg: dict) -> None:
        tool_calls = msg.get("tool_calls")
        async with db_factory() as db:
            await SessionService(db).append(
                req.session_id,
                role=msg["role"],
                content=msg.get("content") or "",
                task_id=task_id,
                tool_calls=tool_calls,
                tool_call_id=msg.get("tool_call_id"),
            )
    async def run():
        try:
            await runner.job(req, task_id, on_progress, on_token, on_message, on_reasoning,
                             history=history, control=control)
        finally:
            _active.pop(req.session_id, None)

    control.job = asyncio.create_task(run())
    return TaskResponse(task_id=task_id, session_id=session_id)


@router.post("/session/{session_id}/tasks/{task_id}/stop")
async def stop_task(session_id: str, task_id: str, db_factory: DbFactoryDep) -> StopTaskResponse:
    control = _active.get(session_id)
    if control is not None and control.task_id == task_id and control.job is not None:
        control.stop()
        # 请求断开时，后台仍需完成状态和半截回答的保存。
        await asyncio.shield(control.job)
    async with db_factory() as db:
        status = await db.scalar(select(Task.status).where(
            Task.id == task_id, Task.session_id == session_id,
        ))
    if status is None:
        raise HTTPException(404, "任务不存在")
    return StopTaskResponse(task_id=task_id, status=status)


@router.get(
    "/events/{session_id}",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def sse_endpoint(request: Request, session_id: str, first_task: str | None = None):
    claims = read_token(request)

    async def authorized_events():
        from contextlib import aclosing
        from time import monotonic
        check_at = monotonic() + 2
        async with aclosing(sse_service.generate(session_id, first_task)) as stream:
            async for event in stream:
                if monotonic() >= check_at:
                    if not await lookup(claims):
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

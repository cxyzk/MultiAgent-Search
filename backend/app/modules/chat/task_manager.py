"""单进程任务调度。后台回调只捕获工厂，不持有请求级数据库会话。"""
import asyncio
import uuid
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .schemas import StopTaskResponse, TaskRequest, TaskResponse
from .service import TaskControl, TaskRunner
from .session_service import SessionNotFound, SessionService
from .sse import sse_service
from .task_service import TaskService

_active: dict[str, TaskControl] = {}


class SessionBusy(Exception):
    pass


class TaskNotFound(Exception):
    pass


@dataclass(frozen=True)
class RetryRequest:
    session_id: str
    last_id: str


class TaskManager:
    def __init__(self, factory: async_sessionmaker[AsyncSession]):
        self.factory = factory
        self.runner = TaskRunner(factory)

    async def start(self, req: TaskRequest | RetryRequest) -> TaskResponse:
        new_session = req.session_id is None
        session_id = req.session_id or str(uuid.uuid4())
        if isinstance(req, TaskRequest):
            req = req.model_copy(update={"session_id": session_id})
        if session_id in _active:
            async with self.factory() as db:
                if not await SessionService(db).exists(session_id):
                    raise SessionNotFound(session_id)
            raise SessionBusy(session_id)

        task_id = uuid.uuid4().hex
        control = TaskControl(task_id)
        _active[session_id] = control
        try:
            if isinstance(req, RetryRequest):
                control.last_id = req.last_id
                req, history = await self.runner.prepare_retry(session_id, req.last_id, task_id)
            else:
                history = await self.runner.prepare(req, task_id, new_session=new_session)
            if new_session:
                sse_service.buffer_first_turn(session_id, task_id)
        except BaseException:
            _active.pop(session_id, None)
            raise

        async def on_progress(payload: dict) -> None:
            await sse_service.push(session_id, {**payload, "task_id": task_id})

        async def on_token(delta: str) -> None:
            # 直播：文本增量立刻推送，不等汇总
            await sse_service.push(session_id, {"type": "token", "task_id": task_id, "delta": delta})

        async def on_reasoning(delta: str) -> None:
            # 思考过程单独推（reasoning_content），前端折叠展示，不和正文混在一起
            await sse_service.push(session_id, {"type": "reasoning", "task_id": task_id, "delta": delta})

        # 主图消息落库钩子，子图的展示轨迹由 TaskRunner 单独保存。
        async def on_message(msg: dict) -> None:
            tool_calls = msg.get("tool_calls")
            async with self.factory() as db:
                await SessionService(db).append(
                    session_id,
                    role=msg["role"],
                    content=msg.get("content") or "",
                    task_id=task_id,
                    tool_calls=tool_calls,
                    tool_call_id=msg.get("tool_call_id"),
                )

        async def run():
            try:
                await self.runner.job(req, task_id, on_progress, on_token, on_message, on_reasoning,
                                      history=history, control=control)
            finally:
                _active.pop(session_id, None)

        control.job = asyncio.create_task(run())
        return TaskResponse(task_id=task_id, session_id=session_id)

    async def stop(self, session_id: str, task_id: str) -> StopTaskResponse:
        control = _active.get(session_id)
        if control is not None and control.task_id == task_id and control.job is not None:
            control.stop()
            # 请求断开时，后台仍需完成状态和半截回答的保存。
            await asyncio.shield(control.job)
        async with self.factory() as db:
            status = await TaskService(db).status(session_id, task_id)
        if status is None:
            raise TaskNotFound(task_id)
        return StopTaskResponse(task_id=task_id, status=status)

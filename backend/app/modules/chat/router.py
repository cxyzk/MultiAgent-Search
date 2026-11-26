from fastapi import APIRouter
from pydantic import BaseModel
import asyncio,json,uuid
from fastapi.responses import StreamingResponse

from .deps import DbFactoryDep, TaskRunnerDep
from .service import SessionService
from .sse import sse_service


router = APIRouter()

class TaskRequest(BaseModel):
    query: str
    session_id: str   # 前端先连 WS 用的身份，提交任务时带上
    client_id: str = ""          # 标签页标识：SSE 只把事件推给这个连接（空则广播）
    deep_think: bool = False     # 深度思考：false=none（不思考），true=high
    web_search: bool = False     # 联网搜索：false=禁止（工具移除）；true=允许（模型自行决定是否调用）


@router.post("/task")
async def create_task(req: TaskRequest, runner: TaskRunnerDep,
                      db_factory: DbFactoryDep):
    '''
    这里的依赖注入口径和普通接口不同，别照搬：
    - runner 注入的是 session 工厂，它要活过 HTTP 响应，不能用请求级 session
    - on_message 每条消息单独开一次短事务，同理不能用请求级 session
    - 参数名用 db_factory 而不是 session_factory：同一个函数里已经有一个
      req.session_id（对话），别让两个 session 混在一起
    '''
    task_id = uuid.uuid4().hex

    # session_id 和 task_id 通过闭包"带进"agent 深处，不用改 run_agent 的签名
    async def on_progress(payload: dict) -> None:
        #这里的payload通过解包再加入这个task_id
        await sse_service.push(req.session_id, {**payload, "task_id": task_id},
                               client_id=req.client_id)

    async def on_token(delta: str) -> None:
        # 直播：文本增量立刻推送，不等汇总
        await sse_service.push(req.session_id, {"type": "token", "task_id": task_id, "delta": delta},
                               client_id=req.client_id)

    async def on_reasoning(delta: str) -> None:
        # 思考过程单独推（reasoning_content），前端折叠展示，不和正文混在一起
        await sse_service.push(req.session_id, {"type": "reasoning", "task_id": task_id, "delta": delta},
                               client_id=req.client_id)

    # ★ 全量轨迹落库钩子：loop 每产生一条消息就调一次
    async def on_message(msg: dict) -> None:
        tool_calls = msg.get("tool_calls")
        async with db_factory() as db:
            await SessionService(db).append(
                req.session_id,
                role=msg["role"],
                content=msg.get("content") or "",
                tool_calls=json.dumps(tool_calls, ensure_ascii=False) if tool_calls else None,
                tool_call_id=msg.get("tool_call_id"),
            )
    asyncio.create_task(runner.job(req, task_id, on_progress, on_token, on_message, on_reasoning))  # 丢后台跑，HTTP 立刻返回
    return {"task_id": task_id, "session_id": req.session_id}


@router.get("/events/{session_id}")
async def sse_endpoint(session_id: str, client_id: str = ""):
    # 有界队列：客户端不再读取（半死连接）时最多积压 200 条，超出丢最旧
    queue: asyncio.Queue = asyncio.Queue(maxsize=200)
    await sse_service.register(session_id, client_id, queue)
    return StreamingResponse(
        sse_service.generate(queue, session_id, client_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",   # 将来 nginx 部署时禁缓冲，事件才实时到达
        },
    )


@router.get("/debug/sse")
async def debug_sse():
    """排查用：当前每个会话注册了哪些 client_id（仅本地开发使用）。"""
    return {sid: list(clients.keys()) for sid, clients in sse_service.sse_queues.items()}

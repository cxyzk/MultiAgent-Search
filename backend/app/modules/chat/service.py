"""后台任务编排。每个持久化步骤使用独立的短事务。"""
import asyncio
import logging
import time
from dataclasses import dataclass
from functools import partial

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.agent_budget import ModelBudgetExceeded, ModelCallTimeout
from app.core.config import settings
from app.core.context import current_task, current_user, memory_refs
from app.core.usage import summarize_task_usage
from app.modules.agent.main import run_main_agent
from app.modules.agent.trace import trace_sink
from app.modules.knowledge.service import KBService
from app.modules.memory.context_builder import HistoryLoader
from app.modules.memory.evidence import reference_urls
from app.modules.memory.service import load_history
from app.modules.memory.personal import with_personal_memory
from .sse import sse_service
from .repositories.message import MessageRepository
from .repositories.session import SessionRepository
from .repositories.task import TaskRepository
from .session_service import SessionNotFound, SessionService, USER_STOPPED
from .task_service import TaskService


__all__ = ["SessionService", "TaskService", "TaskRunner", "TaskControl", "SessionNotFound"]

logger = logging.getLogger(__name__)


@dataclass
class TaskControl:
    task_id: str
    job: asyncio.Task[None] | None = None
    generation: asyncio.Task[str] | None = None
    stop_requested: bool = False

    def stop(self) -> None:
        if self.stop_requested:
            return
        self.stop_requested = True
        if self.generation is not None and not self.generation.done():
            self.generation.cancel()


class TaskRunner:
    """后台级：跑 agent 循环，生命周期远超 HTTP 响应。

    为什么构造函数拿的是 session 工厂而不是 session：
    请求级的 AsyncSession 会在响应结束时被 FastAPI 关掉，而这里要跑几十秒。
    所以事务边界由 job 自己用 `async with self._session_factory()` 圈定，
    一次事务用完即弃，不跨 await 长期持有同一个 session。
    """

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]):
        self._session_factory = session_factory

    async def prepare(self, req, task_id: str, *, new_session: bool) -> HistoryLoader | None:
        """提交会话、任务及提问后才允许返回 ID。"""
        async with self._session_factory.begin() as db:
            sessions = SessionRepository(db, current_user.get().id)
            if new_session:
                await sessions.create(req.session_id, req.query[:60])
                history = None
            else:
                if not await sessions.exists(req.session_id, lock=True):
                    raise SessionNotFound(req.session_id)
                # 延迟加载，避免在持有会话行锁时调用摘要模型。
                history = partial(load_history, self._session_factory, req.session_id)
                await sessions.touch(req.session_id)
            await TaskRepository(db).create(task_id, req.session_id, req.query)
            MessageRepository(db).add(req.session_id, "user", req.query, task_id)
        return history

    async def job(self, req, task_id, on_progress, on_token, on_message, on_reasoning=None,
                  *, history: HistoryLoader | list[dict] | None, control: TaskControl | None = None) -> None:
        # 把 session/task 放进请求上下文：深层 LLM 调用据此记录归属（并行任务互不串）
        ctx_token = current_task.set({"session_id": req.session_id, "task_id": task_id})
        # 思考过程：透传给前端的同时留一份，任务结束时挂到最终回答上
        reasoning_parts: list[str] = []
        reasoning_offset = 0
        answer_parts: list[str] = []
        started_at = time.perf_counter()
        first_token_at: float | None = None
        trace_lock = asyncio.Lock()
        trace_seq = 0
        trace_failed = False

        async def write_trace(payload: dict) -> None:
            nonlocal trace_seq, trace_failed
            async with trace_lock:
                if trace_failed:
                    return
                trace_seq += 1
                payload = {**payload, "reasoning_offset": reasoning_offset}
                try:
                    async with self._session_factory.begin() as db:
                        TaskRepository(db).add_trace(task_id, trace_seq, payload)
                except SQLAlchemyError:
                    trace_failed = True
                    logger.exception("任务 %s 轨迹写入失败", task_id)
                    return
                await sse_service.push(req.session_id, {
                    **payload, "type": "trace", "task_id": task_id, "seq": trace_seq,
                })

        async def forward_reasoning(delta: str) -> None:
            nonlocal reasoning_offset
            reasoning_parts.append(delta)
            # 与前端 String.slice 的 UTF-16 下标一致，包括 emoji。
            reasoning_offset += len(delta.encode("utf-16-le")) // 2
            if on_reasoning:
                await on_reasoning(delta)

        async def forward_token(delta: str) -> None:
            nonlocal first_token_at
            answer_parts.append(delta)
            if first_token_at is None:
                first_token_at = time.perf_counter()   # 首个回答 token：思考阶段结束
            if on_token:
                await on_token(delta)

        async def generate() -> str:
            async with asyncio.timeout(settings.agent_task_timeout):
                async with self._session_factory() as db:
                    kb_titles = await KBService(db).list_titles()
                # 智能搜索：false = 禁止联网（工具会被移除）；true = 允许，是否调用由模型自行决定
                query = req.query
                web_search = getattr(req, "web_search", False)
                return await run_main_agent(query,
                                              on_progress=on_progress,
                                              history=history if isinstance(history, list) else [],
                                              history_loader=with_personal_memory(self._session_factory, history),
                                              on_token=forward_token,
                                              on_message=on_message,
                                              deep_think=getattr(req, "deep_think", False),
                                              on_reasoning=forward_reasoning,
                                              allow_search=web_search,
                                              kb_titles=kb_titles)

        refs = []
        refs_token = memory_refs.set(refs)
        trace_token = trace_sink.set(write_trace)
        try:
            await sse_service.push(req.session_id, {
                "type": "started", "task_id": task_id, "query": req.query,
            })
            if control is None:
                result = await generate()
            else:
                if not control.stop_requested:
                    control.generation = asyncio.create_task(generate())
                    try:
                        result = await control.generation
                    except asyncio.CancelledError:
                        if not control.stop_requested or asyncio.current_task().cancelling():
                            raise
                if control.stop_requested and (control.generation is None or control.generation.cancelled()):
                    await self._save_stopped_answer(
                        req.session_id, task_id, "".join(answer_parts), "".join(reasoning_parts),
                    )
                    return

            # 主图回调已保存回答正文，这里补齐用量和展示信息。
            usage = await summarize_task_usage(task_id)
            if refs:
                usage["memories"] = refs
            # "已思考（用时 N 秒）"= 开始 → 首个回答 token；和 LLM 总耗时是两个口径
            if first_token_at is not None:
                usage["thinking_ms"] = int((first_token_at - started_at) * 1000)
            # 展示数据持久化：思考过程 + 用量挂到最后一条 assistant（= 最终回答）
            async with self._session_factory.begin() as db:
                await MessageRepository(db).complete_answer(
                    task_id, "".join(reasoning_parts) or None, usage or None, reference_urls(result),
                )
                await TaskRepository(db).finish(task_id, "done")
            await sse_service.push(req.session_id, {"type": "result", "task_id": task_id, "content": result, "usage": usage})
        except asyncio.CancelledError:
            await self._report_failure(req.session_id, task_id, "interrupted", "任务已中断")
            raise
        except TimeoutError:
            await self._report_failure(req.session_id, task_id, "error", "任务执行超时")
        except (ModelCallTimeout, ModelBudgetExceeded) as exc:
            await self._report_failure(req.session_id, task_id, "error", str(exc))
        except Exception as exc:
            logger.exception("任务 %s 执行失败", task_id)
            await self._report_failure(
                req.session_id, task_id, "error", "任务执行失败，请重试", detail=str(exc),
            )
        finally:
            memory_refs.reset(refs_token)
            trace_sink.reset(trace_token)
            current_task.reset(ctx_token)   # ★ 复位，避免上下文泄漏到后续任务

    async def _report_failure(self, session_id: str, task_id: str, status: str,
                              message: str, *, detail: str | None = None) -> None:
        try:
            async with self._session_factory() as db:
                await TaskService(db).finish_task(task_id, status, error=detail or message)
        except Exception:
            logger.exception("任务 %s 状态写入失败", task_id)
        await sse_service.push(session_id, {"type": "error", "task_id": task_id, "error": message})

    async def _save_stopped_answer(self, session_id: str, task_id: str,
                                   content: str, reasoning: str) -> None:
        async with self._session_factory.begin() as db:
            # 模型可能刚完成消息落库，优先使用已经保存的回答。
            messages = MessageRepository(db)
            answer = await messages.annotate_last_text_answer(task_id, reasoning or None)
            if answer is not None:
                content = answer
            elif content.strip():
                messages.add(session_id, "assistant", content, task_id, reasoning=reasoning or None)
                await SessionRepository(db, current_user.get().id).touch(session_id)
            await TaskRepository(db).finish(task_id, "interrupted", USER_STOPPED)
        await sse_service.push(session_id, {
            "type": "stopped", "task_id": task_id, "content": content if content.strip() else "",
        })

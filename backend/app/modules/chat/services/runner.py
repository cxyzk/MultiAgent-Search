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
from app.core.context import current_task, current_user, memory_changes, memory_refs
from app.core.usage import summarize_task_usage
from app.modules.agent.main import run_main_agent
from app.modules.agent.utils.tool_markup import ToolMarkupError
from app.modules.agent.utils.trace import trace_sink
from app.modules.knowledge.services.knowledge import KBService
from app.modules.memory.utils.context import HistoryLoader
from app.modules.memory.utils.evidence import reference_urls
from app.modules.memory.services.history import load_history
from app.modules.memory.services.context import with_personal_memory
from .sse import StreamCheckpoint, sse_service
from ..repositories.message import MessageRepository
from ..repositories.session import SessionRepository
from ..repositories.task import TaskRepository
from ..schemas import TaskRequest
from .session import SessionNotFound, USER_STOPPED
from .task import TaskService


logger = logging.getLogger(__name__)


class RetryConflict(Exception):
    pass


@dataclass
class TaskControl:
    task_id: str
    last_id: str | None = None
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
            await TaskRepository(db).create(
                task_id, req.session_id, req.query,
                deep_think=getattr(req, "deep_think", False),
            )
            MessageRepository(db).add(req.session_id, "user", req.query, task_id)
        return history

    async def prepare_retry(self, session_id: str, last_id: str, task_id: str,
                            timezone: str | None = None) -> tuple[TaskRequest, HistoryLoader]:
        """锁定会话后核对最后一次执行，原提问只改关联，不追加消息。"""
        async with self._session_factory.begin() as db:
            owner_id = current_user.get().id
            sessions = SessionRepository(db, owner_id)
            if not await sessions.exists(session_id, lock=True):
                raise SessionNotFound(session_id)
            tasks = TaskRepository(db)
            recent = await tasks.list_recent(session_id, owner_id, 1)
            if not recent or recent[0]["id"] != last_id:
                raise RetryConflict(last_id)
            last = recent[0]
            if (last["status"] not in ("error", "interrupted")
                    or last["interrupt_reason"] == "user_stop" or last["error"] == USER_STOPPED):
                raise RetryConflict(last_id)
            req = TaskRequest(
                session_id=session_id, query=last["query"], deep_think=bool(last["deep_think"]),
                timezone=timezone,
            )
            await tasks.create(task_id, session_id, req.query, deep_think=req.deep_think)
            if not await MessageRepository(db).reassign_question(session_id, last_id, task_id):
                raise RetryConflict(last_id)
            await sessions.touch(session_id)
        return req, partial(load_history, self._session_factory, session_id)

    async def job(self, req, task_id, on_progress, on_token, on_message, on_reasoning=None,
                  *, history: HistoryLoader | list[dict] | None, control: TaskControl | None = None) -> None:
        # 把 session/task 放进请求上下文：深层 LLM 调用据此记录归属（并行任务互不串）
        ctx_token = current_task.set({
            "session_id": req.session_id, "task_id": task_id,
            "timezone": getattr(req, "timezone", None),
        })
        # 思考过程：透传给前端的同时留一份，任务结束时挂到最终回答上
        checkpoint = StreamCheckpoint(task_id)
        reasoning_parts = checkpoint.reasoning
        reasoning_offset = 0
        answer_parts = checkpoint.answer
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
                return await run_main_agent(
                    req.query,
                    on_progress=on_progress,
                    history=history if isinstance(history, list) else [],
                    history_loader=with_personal_memory(self._session_factory, history),
                    on_token=forward_token,
                    on_message=on_message,
                    deep_think=getattr(req, "deep_think", False),
                    on_reasoning=forward_reasoning,
                    search_preference=getattr(req, "search_preference", None),
                    timezone=getattr(req, "timezone", None),
                    kb_titles=kb_titles,
                )

        refs = []
        changes = []
        refs_token = memory_refs.set(refs)
        changes_token = memory_changes.set(changes)
        trace_token = trace_sink.set(write_trace)
        sse_service.checkpoints[req.session_id] = checkpoint
        try:
            await sse_service.push(req.session_id, {
                "type": "started", "task_id": task_id, "query": req.query,
                **({"last_id": control.last_id} if control and control.last_id else {}),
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
            if changes:
                usage["memory_updates"] = changes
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
        except (ModelCallTimeout, ModelBudgetExceeded, ToolMarkupError) as exc:
            await self._report_failure(req.session_id, task_id, "error", str(exc))
        except Exception as exc:
            logger.exception("任务 %s 执行失败", task_id)
            await self._report_failure(
                req.session_id, task_id, "error", "任务执行失败，请重试", detail=str(exc),
            )
        finally:
            if sse_service.checkpoints.get(req.session_id) is checkpoint:
                del sse_service.checkpoints[req.session_id]
            memory_refs.reset(refs_token)
            memory_changes.reset(changes_token)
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
            await TaskRepository(db).finish(task_id, "interrupted", USER_STOPPED, interrupt_reason="user_stop")
        await sse_service.push(session_id, {
            "type": "stopped", "task_id": task_id, "content": content if content.strip() else "",
        })

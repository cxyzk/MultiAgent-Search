"""对话模块的业务层：会话/消息读写、任务状态、后台编排。

三个类放在一个文件里，但**寿命不同**，看构造参数就能分辨：

    SessionService(db)              请求级，跟着响应一起关
    TaskService(db)                 请求级，同上
    TaskRunner(session_factory)     跨请求后台，自己开/关事务

前两个拿的是本请求已经开好的 AsyncSession；TaskRunner 必须自己开事务，
因为请求级的 session 在它跑完之前就被 FastAPI 关掉了。
这条区分是本项目最容易踩的坑，中间的注释不是洁癖。

（SSEService 不在这里：它没有 db 依赖，是进程级单例，住 sse.py。）
"""
from sqlalchemy.dialects.postgresql import insert
import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial

from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.agent_budget import ModelBudgetExceeded, ModelCallTimeout
from app.core.config import settings
from app.core.context import current_task
from app.core.context import memory_refs
from app.core.usage import summarize_task_usage
from app.db.models import Message, Session, Task, TaskTraceEvent
from app.modules.agent.main import run_main_agent
from app.modules.agent.trace import trace_sink
from app.modules.knowledge.service import KBService
from app.modules.memory.context_builder import HistoryLoader
from app.modules.memory.evidence import reference_urls
from app.modules.memory.service import load_history, recent_history
from app.modules.memory.personal import with_personal_memory
from app.core.context import current_user
from .sse import sse_service

logger = logging.getLogger(__name__)
USER_STOPPED = "已停止"


# ---------------------------- 请求级：持有 AsyncSession ----------------------------


class SessionService:
    """持久化版会话历史：写侧保存主图消息，读侧只挑文本轮

    构造时注入本请求的 AsyncSession，方法内统一用 self.db。约定：
    - 实例寿命 = 请求寿命：别缓存、别塞进后台任务、别跨协程共享（AsyncSession 非并发安全）
    - 仍由各方法自己 commit，保持原有事务节奏，不在这里做统一的 UoW 收口
    """

    def __init__(self, db: AsyncSession):
        self.db = db

    async def ensure_session(self, session_id: str, title: str = "") -> None:
        """会话不存在就创建；已存在就跳过"""
        await self.db.execute(
            insert(Session).values(owner_id=current_user.get().id, id=session_id, title=title[:60])
            .on_conflict_do_nothing(index_elements=[Session.id])
        )
        await self.db.commit()

    async def append(self, session_id: str, role: str, content: str = "",
                     task_id: str | None = None,
                     tool_calls: list[dict] | None = None,
                     tool_call_id: str | None = None
                     ) -> None:
        self.db.add(Message(
            session_id=session_id,task_id=task_id,role=role,content=content,
            tool_calls=tool_calls,tool_call_id=tool_call_id
        ))
        await self.db.execute(
            update(Session).where(Session.id == session_id)
            .values(updated_at=datetime.now(UTC))
        )
        await self.db.commit()

    async def get_history(self, session_id: str, limit: int | None = None) -> list[dict]:
        """倒序读取已完成的问答，旧数据缺少 task_id 时按相邻角色配对。"""
        messages, _ = await recent_history(self.db, session_id, settings.agent_history_tokens, limit)
        return messages

    async def list_sessions(self) -> list[dict]:
        """侧边栏：最近聊的排前面"""
        stmt = (
            select(Session.id, Session.title, Session.updated_at)
            .where(Session.owner_id == current_user.get().id)
            .order_by(Session.updated_at.desc())
        )
        rows = (await self.db.execute(stmt)).all()
        return [{"id": i, "title": t, "updated_at": u} for i, t, u in rows]

    async def list_messages(self, session_id: str) -> list[dict]:
        """给前端恢复聊天记录：正序、同样只展示文本轮"""
        stmt = (
            select(Message.role, Message.content, Message.created_at,
                   Message.reasoning, Message.usage_json, Task.error, Message.task_id,
                   select(TaskTraceEvent.task_id)
                   .where(TaskTraceEvent.task_id == Message.task_id).exists())
            .outerjoin(Task, Message.task_id == Task.id)
            .where(
                Message.session_id == session_id,
                Message.role.in_(("user", "assistant")),
                Message.tool_calls.is_(None),
                Message.content != "",
            )
            .order_by(Message.id.asc())
        )
        rows = (await self.db.execute(stmt)).all()

        result: list[dict] = []
        for role, content, created_at, reasoning, usage_json, task_error, task_id, has_trace in rows:
            item = {"role": role, "content": content, "created_at": created_at}
            if task_id:
                item["task_id"] = task_id
            if role == "user" and has_trace:
                item["has_trace"] = True
            if reasoning:
                item["reasoning"] = reasoning
            if usage_json:
                item["usage"] = usage_json
            if role == "assistant" and task_error == USER_STOPPED:
                item["stopped"] = True
            result.append(item)
        return result

    async def delete_session(self, session_id: str) -> None:
        """删会话；messages 靠外键 CASCADE 一并清掉"""
        row = await self.db.get(Session, session_id)
        if row is not None:
            await self.db.delete(row)
            await self.db.commit()

    async def rename_session(self, session_id: str, title: str) -> str | None:
        '''重命名会话'''
        saved_title = await self.db.scalar(
            update(Session).where(Session.id == session_id).values(title=title[:30])
            .returning(Session.title)
        )
        await self.db.commit()
        return saved_title


class TaskService:
    """请求级：任务记录读写。持有本请求的 AsyncSession。"""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_trace(self, session_id: str, task_id: str) -> dict | None:
        stmt = (
            select(Task.status, TaskTraceEvent)
            .outerjoin(TaskTraceEvent, TaskTraceEvent.task_id == Task.id)
            .where(Task.session_id == session_id, Task.id == task_id)
            .order_by(TaskTraceEvent.seq)
        )
        rows = (await self.db.execute(stmt)).all()
        if not rows:
            return None
        return {
            "status": rows[0].status,
            "events": [event.as_event() for _, event in rows if event is not None],
        }

    async def create_task(self, task_id: str, session_id: str, query: str) -> None:
        """任务开始：落一条 running 记录"""
        self.db.add(Task(id=task_id, session_id=session_id, status="running", query=query))
        await self.db.commit()

    async def finish_task(self, task_id: str, status: str, error: str | None = None) -> None:
        """任务收尾：done / error，记录结束时间"""
        await self.db.execute(
            update(Task).where(Task.id == task_id)
            .values(status=status, error=error, finished_at=datetime.now(UTC))
        )
        await self.db.commit()

    async def list_tasks(self, session_id: str, limit: int = 20) -> list[dict]:
        """会话的任务记录，最近的在前"""
        stmt = (
            select(Task.id, Task.status, Task.query, Task.error, Task.created_at, Task.finished_at)
            .where(Task.session_id == session_id)
            .order_by(Task.created_at.desc())
            .limit(limit)
        )
        rows = (await self.db.execute(stmt)).all()
        return [
            {"id": i, "status": s, "query": q, "error": e,
             "created_at": c, "finished_at": f}
            for i, s, q, e, c, f in rows
        ]


# ---------------------- 后台级：持有 session 工厂，自己圈事务 ----------------------


class SessionNotFound(Exception):
    pass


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
            if new_session:
                db.add(Session(owner_id=current_user.get().id, id=req.session_id, title=req.query[:60]))
                await db.flush()
                history = None
            else:
                session = await db.get(Session, req.session_id, with_for_update=True)
                if session is None or session.owner_id != current_user.get().id:
                    raise SessionNotFound(req.session_id)
                # 等主图算出实际窗口后再加载，避免在持有会话行锁时调用摘要模型。
                history = partial(load_history, self._session_factory, req.session_id)
                session.updated_at = datetime.now(UTC)
            db.add(Task(id=task_id, session_id=req.session_id, status="running", query=req.query))
            await db.flush()
            db.add(Message(session_id=req.session_id, task_id=task_id, role="user", content=req.query))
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
                        db.add(TaskTraceEvent.from_event(task_id, trace_seq, payload))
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

            # ④ 只推送，不再落库（原来的 append(assistant) 删掉）；附上本任务的用量汇总
            usage = await summarize_task_usage(task_id)
            if refs:
                usage["memories"] = refs
            # "已思考（用时 N 秒）"= 开始 → 首个回答 token；和 LLM 总耗时是两个口径
            if first_token_at is not None:
                usage["thinking_ms"] = int((first_token_at - started_at) * 1000)
            # 展示数据持久化：思考过程 + 用量挂到最后一条 assistant（= 最终回答）
            async with self._session_factory.begin() as db:
                last_assistant_id = (
                    select(Message.id)
                    .where(Message.task_id == task_id, Message.role == "assistant")
                    .order_by(Message.id.desc())
                    .limit(1)
                ).scalar_subquery()
                await db.execute(
                    update(Message).where(Message.id == last_assistant_id).values(
                        reasoning="".join(reasoning_parts) or None,
                        usage_json=usage or None,
                        reference_urls=reference_urls(result),
                    )
                )
                await db.execute(
                    update(Task).where(Task.id == task_id).values(
                        status="done", finished_at=datetime.now(UTC),
                    )
                )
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
            answer = await db.scalar(
                select(Message).where(
                    Message.task_id == task_id, Message.role == "assistant",
                    Message.tool_calls.is_(None), Message.content != "",
                ).order_by(Message.id.desc()).limit(1)
            )
            if answer is not None:
                content = answer.content
                answer.reasoning = reasoning or None
            elif content.strip():
                db.add(Message(session_id=session_id, task_id=task_id, role="assistant",
                               content=content, reasoning=reasoning or None))
                await db.execute(update(Session).where(Session.id == session_id).values(
                    updated_at=datetime.now(UTC),
                ))
            await db.execute(update(Task).where(Task.id == task_id).values(
                status="interrupted", error=USER_STOPPED, finished_at=datetime.now(UTC),
            ))
        await sse_service.push(session_id, {
            "type": "stopped", "task_id": task_id, "content": content if content.strip() else "",
        })

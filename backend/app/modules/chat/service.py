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
import json
import time
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.context import current_task
from app.core.usage import summarize_task_usage
from app.db.models import Message, Session, Task
from app.modules.agent.main import run_main_agent
from app.modules.knowledge.service import KBService
from .sse import sse_service


# ---------------------------- 请求级：持有 AsyncSession ----------------------------


class SessionService:
    """持久化版会话历史：写侧全量轨迹，读侧只挑文本轮

    构造时注入本请求的 AsyncSession，方法内统一用 self.db。约定：
    - 实例寿命 = 请求寿命：别缓存、别塞进后台任务、别跨协程共享（AsyncSession 非并发安全）
    - 仍由各方法自己 commit，保持原有事务节奏，不在这里做统一的 UoW 收口
    """

    MAX_MESSAGES = 20  # 回填上限，超出丢最老的（现在丢在 SQL 的 LIMIT 里）

    def __init__(self, db: AsyncSession):
        self.db = db

    async def ensure_session(self, session_id: str, title: str = "") -> None:
        """会话不存在就创建；已存在就跳过"""
        if await self.db.get(Session, session_id) is None:
            self.db.add(Session(id=session_id, title=title[:60]))
            await self.db.commit()

    async def append(self, session_id: str, role: str, content: str = "",
                     tool_calls: str | None = None,
                     tool_call_id: str | None = None
                     ) -> None:
        self.db.add(Message(
            session_id=session_id,role=role,content=content,
            tool_calls=tool_calls,tool_call_id=tool_call_id
        ))
        await self.db.execute(
            update(Session).where(Session.id == session_id)
            .values(updated_at=datetime.now())
        )
        await self.db.commit()

    async def get_history(self, session_id: str, limit: int = MAX_MESSAGES) -> list[dict]:
        """回填给 LLM：只取文本轮，倒序切最近 N 条再反转成正序"""
        stmt=(select(Message.role,Message.content).where(
            Message.session_id == session_id,
            Message.role.in_(("user", "assistant")),
            Message.content != "",  # ← 妙在这：assistant 中间轮 content 为空，天然被滤掉
        )
        .order_by(Message.id.desc())
        .limit(limit)
        )
        rows=(await self.db.execute(stmt)).all()
        return [{"role": r, "content": c} for r, c in reversed(rows)]

    async def list_sessions(self) -> list[dict]:
        """侧边栏：最近聊的排前面"""
        stmt = (
            select(Session.id, Session.title, Session.updated_at)
            .order_by(Session.updated_at.desc())
        )
        rows = (await self.db.execute(stmt)).all()
        return [{"id": i, "title": t, "updated_at": str(u)} for i, t, u in rows]

    async def list_messages(self, session_id: str) -> list[dict]:
        """给前端恢复聊天记录：正序、同样只展示文本轮"""
        stmt = (
            select(Message.role, Message.content, Message.created_at,
                   Message.reasoning, Message.usage_json)
            .where(
                Message.session_id == session_id,
                Message.role.in_(("user", "assistant")),
                Message.content != "",
            )
            .order_by(Message.id.asc())
        )
        rows = (await self.db.execute(stmt)).all()

        result: list[dict] = []
        for role, content, created_at, reasoning, usage_json in rows:
            item = {"role": role, "content": content, "created_at": str(created_at)}
            if reasoning:
                item["reasoning"] = reasoning
            if usage_json:
                try:
                    item["usage"] = json.loads(usage_json)
                except json.JSONDecodeError:
                    pass   # 坏数据不影响回填
            result.append(item)
        return result

    async def delete_session(self, session_id: str) -> None:
        """删会话；messages 靠外键 CASCADE 一并清掉"""
        row = await self.db.get(Session, session_id)
        if row is not None:
            await self.db.delete(row)
            await self.db.commit()

    async def rename_session(self, session_id: str, title: str) -> None:
        '''重命名会话'''
        await self.db.execute(
            update(Session).where(Session.id == session_id).values(title=title[:60])
        )
        await self.db.commit()


class TaskService:
    """请求级：任务记录读写。持有本请求的 AsyncSession。"""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_task(self, task_id: str, session_id: str, query: str) -> None:
        """任务开始：落一条 running 记录"""
        self.db.add(Task(id=task_id, session_id=session_id, status="running", query=query))
        await self.db.commit()

    async def finish_task(self, task_id: str, status: str, error: str | None = None) -> None:
        """任务收尾：done / error，记录结束时间"""
        await self.db.execute(
            update(Task).where(Task.id == task_id)
            .values(status=status, error=error, finished_at=datetime.now())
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
             "created_at": str(c), "finished_at": str(f) if f else None}
            for i, s, q, e, c, f in rows
        ]


# ---------------------- 后台级：持有 session 工厂，自己圈事务 ----------------------


class TaskRunner:
    """后台级：跑 agent 循环，生命周期远超 HTTP 响应。

    为什么构造函数拿的是 session 工厂而不是 session：
    请求级的 AsyncSession 会在响应结束时被 FastAPI 关掉，而这里要跑几十秒。
    所以事务边界由 job 自己用 `async with self._session_factory()` 圈定，
    一次事务用完即弃，不跨 await 长期持有同一个 session。
    """

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]):
        self._session_factory = session_factory

    async def job(self, req, task_id, on_progress, on_token, on_message, on_reasoning=None) -> None:
        # 把 session/task 放进请求上下文：深层 LLM 调用据此记录归属（并行任务互不串）
        ctx_token = current_task.set({"session_id": req.session_id, "task_id": task_id})
        # 思考过程：透传给前端的同时留一份，任务结束时挂到最终回答上
        reasoning_parts: list[str] = []
        started_at = time.perf_counter()
        first_token_at: float | None = None

        async def forward_reasoning(delta: str) -> None:
            reasoning_parts.append(delta)
            if on_reasoning:
                await on_reasoning(delta)

        async def forward_token(delta: str) -> None:
            nonlocal first_token_at
            if first_token_at is None:
                first_token_at = time.perf_counter()   # 首个回答 token：思考阶段结束
            if on_token:
                await on_token(delta)
        try:
            async with self._session_factory() as db:
                sessions = SessionService(db)
                tasks = TaskService(db)
                # ① 读【旧】历史（此时本次提问还没落库）
                history = await sessions.get_history(req.session_id)
                # ② 建会话 + 落 user（两个都不能省，顺序也不能反）
                await sessions.ensure_session(req.session_id, title=req.query[:60])
                await sessions.append(req.session_id, role="user", content=req.query)
                await tasks.create_task(task_id, req.session_id, req.query)
                # ③ 知识库主题清单：让模型知道"哪些问题该先查库"
                kb_titles = await KBService(db).list_titles()
            # 智能搜索：false = 禁止联网（工具会被移除）；true = 允许，是否调用由模型自行决定
            query = req.query
            web_search = getattr(req, "web_search", False)
            result = await run_main_agent(query,
                                          on_progress=on_progress,
                                          history=history,
                                          on_token=forward_token,
                                          on_message=on_message,
                                          deep_think=getattr(req, "deep_think", False),
                                          on_reasoning=forward_reasoning,
                                          allow_search=web_search,
                                          kb_titles=kb_titles)
            async with self._session_factory() as db:
                await TaskService(db).finish_task(task_id, "done")

            # ④ 只推送，不再落库（原来的 append(assistant) 删掉）；附上本任务的用量汇总
            usage = await summarize_task_usage(task_id)
            # "已思考（用时 N 秒）"= 开始 → 首个回答 token；和 LLM 总耗时是两个口径
            if first_token_at is not None:
                usage["thinking_ms"] = int((first_token_at - started_at) * 1000)
            # 展示数据持久化：思考过程 + 用量挂到最后一条 assistant（= 最终回答）
            async with self._session_factory() as db:
                last_assistant_id = (
                    select(Message.id)
                    .where(Message.session_id == req.session_id, Message.role == "assistant")
                    .order_by(Message.id.desc())
                    .limit(1)
                ).scalar_subquery()
                await db.execute(
                    update(Message).where(Message.id == last_assistant_id).values(
                        reasoning="".join(reasoning_parts) or None,
                        usage_json=json.dumps(usage, ensure_ascii=False) if usage else None,
                    )
                )
                await db.commit()
            await sse_service.push(req.session_id, {"type": "result", "task_id": task_id, "content": result, "usage": usage},
                                   client_id=getattr(req, "client_id", ""))
        except Exception as e:
            async with self._session_factory() as db:
                await TaskService(db).finish_task(task_id, "error", error=str(e))  # ★ 补上这两行
            # 后台任务的异常没人接，必须自己兜住推给前端，否则前端永远干等
            await sse_service.push(req.session_id, {"type": "error", "task_id": task_id, "error": str(e)},
                                   client_id=getattr(req, "client_id", ""))
        finally:
            current_task.reset(ctx_token)   # ★ 复位，避免上下文泄漏到后续任务

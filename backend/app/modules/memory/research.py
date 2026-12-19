"""On-demand recall of completed tasks from the caller's other sessions."""
import asyncio
import logging
import math

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import load_only

from app.core.context import current_task, current_user, memory_refs
from app.core.tool_schema import tool_schema
from app.db.models import Message, Session, Task
from app.db.session import SessionLocal
from app.modules.knowledge.retrieval import embedding
from app.modules.knowledge.retrieval.retriever import tokenize
from .personal import memory_enabled
from .evidence import _key, _sources, reference_urls
import re

logger = logging.getLogger(__name__)


class ResearchArgs(BaseModel):
    query: str = Field("", max_length=200, description="主题，留空找最近研究")
    task_id: str = Field("", max_length=64, description="可选，精确复查历史任务")
    top_k: int = Field(3, ge=1, le=3)


RECALL_RESEARCH_SCHEMA = tool_schema(
    "recall_research", "查找本人其他会话的历史研究、结论及原始引用。", ResearchArgs,
)


def _cosine(a, b):
    norm = math.hypot(*a) * math.hypot(*b)
    return math.sumprod(a, b) / norm if norm else 0.0


async def _rank(query, rows):
    if not query:
        return sorted(rows, key=lambda r: bool(r.reference_urls or "http" in r.content), reverse=True), "recent"
    texts = [f"{r.query[:240]}\n{r.content[:360]}" for r in rows]
    terms = set(tokenize(query))
    lexical = [len(terms.intersection(tokenize(t))) / max(1, len(terms)) for t in texts]
    scores = lexical
    mode = "keywords"
    if rows and embedding.embedding_enabled():
        try:
            async with asyncio.timeout(6):
                vector, *others = await embedding.embed([query, *texts])
            scores = [0.8 * _cosine(vector, other) + 0.2 * match
                      for other, match in zip(others, lexical, strict=True)]
            mode = "semantic"
        except Exception as exc:
            logger.warning("历史任务向量检索降级为关键词匹配：%s", type(exc).__name__)
    matches = [(score, row) for score, exact, row in zip(scores, lexical, rows)
               if exact or score >= 0.44]
    matches.sort(key=lambda item: item[0], reverse=True)
    return [row for _, row in matches], mode


async def _result(db, row):
    urls = row.reference_urls if row.reference_urls is not None else reference_urls(row.content)
    stmt = (select(Message)
            .options(load_only(Message.role, Message.content, Message.tool_calls, Message.tool_call_id))
            .where(Message.session_id == row.session_id, Message.task_id == row.id,
                   Message.id < row.answer_id, Message.role.in_(("tool", "assistant")))
            .order_by(Message.id))
    evidence = _sources(list(await db.scalars(stmt)))
    sources = []
    for i, url in enumerate((urls or [s["url"] for s in evidence.values()])[:4], 1):
        key = _key(url)
        if key:
            source = evidence.get(key, {})
            sources.append({"number": i, "url": url, "excerpt": source.get("content", "")[:240]})
    answer = row.content
    return {
        "task_id": row.id, "session_id": row.session_id, "date": row.created_at.isoformat(),
        "question": row.query[:300],
        "historical_answer": answer if len(answer) <= 1000 else answer[:600] + "…[节选]…" + answer[-400:],
        "sources": sources,
    }


async def recall_research(query: str = "", task_id: str = "", top_k: int = 3) -> dict:
    args = ResearchArgs(query=query, task_id=task_id, top_k=top_k)
    active = (current_task.get() or {}).get("session_id")
    if not active:
        return {"tasks": [], "note": "缺少当前会话"}
    answer_id = (select(func.max(Message.id)).where(
        Message.task_id == Task.id, Message.session_id == Task.session_id,
        Message.role == "assistant", Message.tool_calls.is_(None), Message.content != "",
    ).correlate(Task).scalar_subquery())
    stmt = (select(Task.id, Task.session_id, Task.created_at, Task.query,
                   Message.id.label("answer_id"), Message.content, Message.reference_urls)
            .select_from(Task).join(Session, Session.id == Task.session_id)
            .join(Message, Message.id == answer_id)
            .where(Session.owner_id == current_user.get().id, Session.id != active, Task.status == "done")
            .order_by(Task.created_at.desc(), Message.id.desc()))
    memory_call = select(Message.id).where(
        Message.task_id == Task.id, Message.tool_calls.contains([{"function": {"name": "manage_memory"}}])
    ).correlate(Task).exists()
    stmt = stmt.where(~memory_call)
    if args.task_id:
        stmt = stmt.where(Task.id == args.task_id)
    async with SessionLocal() as db:
        if not await memory_enabled(db):
            return {"tasks": [], "note": "长期记忆已关闭"}
        rows = (await db.execute(stmt.limit(47))).all()
    # Never reintroduce explicit account memory commands via research recall.
    candidates = []
    for row in rows:
        question = row.query.strip().removesuffix("。")
        if not re.match(r"^(?:请)?(?:帮我)?(?:记住|更新偏好|更新事实|更新项目背景|忘记)", question):
            candidates.append(row)
    ranked, mode = await _rank("" if args.task_id else args.query.strip(), candidates)
    async with SessionLocal() as db:
        tasks = [await _result(db, row) for row in ranked[:args.top_k]]
    refs = memory_refs.get()
    if refs is not None:
        for task in tasks:
            if not any(ref.get("task_id") == task["task_id"] for ref in refs):
                refs.append(dict(kind="历史研究", name=task["question"], value=task["historical_answer"],
                                 date=task["date"], task_id=task["task_id"], session_id=task["session_id"],
                                 urls=[s["url"] for s in task["sources"]]))
    return {"tasks": tasks, "mode": "task" if args.task_id else mode,
            "note": "历史资料，未经本轮联网核实" if tasks else "没有匹配的历史任务"}

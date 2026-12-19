"""Account memories selected by the main agent from current user input."""
import json
from collections import OrderedDict
from hashlib import sha256
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.context import current_task, current_user, memory_refs
from app.core.tool_schema import tool_schema
from app.db.models import User, UserMemory
from app.db.session import SessionLocal
from .context_builder import HistoryLoader, MESSAGE_OVERHEAD, estimate_tokens, fit_history

Factory = async_sessionmaker[AsyncSession]


class MemoryChange(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    action: Literal["记住", "更新", "忘记"]
    kind: Literal["偏好", "事实", "项目背景"]
    name: str = Field(min_length=1, max_length=64, description="稳定名称，优先复用已有条目")
    value: str = Field(default="", max_length=512, description="长期有效的内容，删除时留空")
    evidence: str = Field(min_length=2, max_length=2048, description="逐字摘录本轮用户消息中作为依据的完整语句")


MEMORY_SCHEMA = tool_schema("manage_memory", "根据当前用户表达保存长期偏好、事实或项目背景，或按要求删除。", MemoryChange)


async def memory_enabled(db, *, lock=False):
    stmt = select(User.memory_enabled).where(User.id == current_user.get().id)
    return await db.scalar(stmt.with_for_update() if lock else stmt)


def memory_tool(query: str):
    async def manage_memory(**kwargs):
        item = MemoryChange(**kwargs)
        if item.name.startswith("摘要正文·"):
            return {"error": "手写摘要请在个性化中直接编辑"}
        if item.evidence not in query or re.search(r"不要记住|不用记|不要保存|别记住|别保存|仅限本轮|仅这次|仅本次|不要删除", query):
            return {"error": "缺少本轮用户授权，未修改"}
        if item.action == "忘记":
            if not re.search(r"忘掉|忘记|删除|删掉|清除|移除|forget|delete", item.evidence, re.I):
                return {"error": "未明确要求删除"}
        elif not item.value or re.search(r"这次|本次|临时|仅限今天|仅本轮|这一次", query):
            return {"error": "缺少长期有效的内容"}
        key = dict(owner_id=current_user.get().id, kind=item.kind, name=item.name)
        async with SessionLocal.begin() as db:
            if not await memory_enabled(db, lock=True):
                return {"error": "长期记忆已关闭"}
            if item.action == "忘记":
                stmt = delete(UserMemory).filter_by(**key)
            elif item.action == "更新":
                stmt = update(UserMemory).filter_by(**key).values(value=item.value, updated_at=func.now())
            else:
                stmt = insert(UserMemory).values(**key, value=item.value).on_conflict_do_nothing()
            changed = await db.scalar(stmt.returning(UserMemory.name))
        if not changed:
            return {"error": "同名记忆已存在，请核对后更新" if item.action == "记住" else "未找到对应记忆"}
        return {"result": f"已{item.action}{item.kind}「{item.name}」"}

    return manage_memory


_snapshots = OrderedDict()
_delta_label = "新增账号记忆（仅供参考）"


def _split_snapshot(entries, summary):
    """Pin only hashes. Never restore stale text or bypass the current token window."""
    session = (current_task.get() or {}).get("session_id")
    if not session:
        return entries, []
    key = (current_user.get().id, session)
    hashes = [sha256(e.encode()).digest() for e in entries]
    marker = sha256(summary.encode()).digest()
    old_marker, base = _snapshots.pop(key, (None, frozenset()))
    if old_marker != marker or not base.issubset(hashes):
        base = frozenset(hashes)
    fixed, delta = [], []
    for entry, digest in zip(entries, hashes):
        (fixed if digest in base else delta).append(entry)
    _snapshots[key] = (marker, base)
    if len(_snapshots) > 512:
        _snapshots.popitem(last=False)
    return fixed, delta


async def personal_context(factory: Factory, tokens: int) -> tuple[list[dict], int]:
    """Keep recent entries whole and leave room for session history."""
    available = min(tokens // 3, 1500)
    content = "账号记忆（仅作背景，以当前要求为准）"
    header = content
    if available <= estimate_tokens(content) + MESSAGE_OVERHEAD:
        return [], tokens
    async with factory() as db:
        if not await memory_enabled(db):
            return [], tokens
        rows = await db.scalars(
            select(UserMemory).where(UserMemory.owner_id == current_user.get().id)
            .order_by(UserMemory.updated_at.desc(), UserMemory.kind, UserMemory.name).limit(64)
        )
        used = 0
        selected = []
        for row in rows:
            entry = json.dumps([row.kind, row.name, row.value], ensure_ascii=False)
            candidate = content + "\n" + entry
            cost = estimate_tokens(candidate) + MESSAGE_OVERHEAD
            if cost <= available:
                content, used = candidate, cost
                selected.append((row, entry))
        # Recency decides admission only. Editing a value must not move it to the front.
        selected.sort(key=lambda pair: (pair[0].kind, pair[0].name))
        content = "\n".join([header, *(entry for _, entry in selected)])
        refs = memory_refs.get()
        if refs is not None:
            refs.extend(dict(kind=r.kind, name=r.name, value=r.value, date=r.updated_at.isoformat())
                        for r, _ in selected)
    if not used:
        return [], tokens
    return [{"role": "assistant", "content": content}], tokens - used


def with_personal_memory(factory: Factory, history: HistoryLoader | list[dict] | None) -> HistoryLoader:
    async def load(tokens, budget):
        personal, remaining = await personal_context(factory, tokens)
        recent = await history(remaining, budget) if callable(history) else fit_history(history or [], remaining)
        if not personal:
            return recent
        header, *entries = personal[0]["content"].split("\n")
        summary = recent[0]["content"] if recent and recent[0]["role"] == "assistant" else ""
        fixed, delta = _split_snapshot(entries, summary)
        if not delta:
            return personal + recent
        prefix = "\n".join([header, *fixed])
        suffix = "\n".join([_delta_label, *delta])
        extra = estimate_tokens(prefix) + estimate_tokens(suffix) + 2 * MESSAGE_OVERHEAD - (tokens - remaining)
        history_cost = sum(estimate_tokens(m["content"]) + MESSAGE_OVERHEAD for m in recent)
        if history_cost + extra > remaining or tokens - remaining + extra > min(1500, tokens // 3):
            return personal + recent
        return [{"role": "assistant", "content": prefix}, *recent, {"role": "assistant", "content": suffix}]

    return load

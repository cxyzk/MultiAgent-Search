"""任务状态流转测试。

注意：这里**不经过 HTTP + asyncio.create_task**（在 pytest-asyncio 下后台任务的
调度不可靠，实测 job 可能根本不执行），而是直接 await job()。
这样测的是"状态机 + 落库"本身，稳定可重复；HTTP 提交链路交给手动冒烟。
"""
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.db.models import Message, Session, Task
from app.db.session import SessionLocal
from app.modules.chat.services.session import SessionService
from app.modules.chat.services.runner import TaskRunner
from app.modules.chat.services.task import TaskService
from app.modules.chat.repositories.message import MessageRepository
import app.modules.chat.services.runner as ts


def _req(session_id: str, query: str = "你好") -> SimpleNamespace:
    return SimpleNamespace(session_id=session_id, query=query)


@pytest.mark.asyncio(loop_scope="session")
async def test_task_done_and_messages_persisted(mock_agent):
    collected: list[dict] = []

    async def on_message(msg: dict) -> None:
        collected.append(msg)
        # 模拟 chat.py 里那个"落到 messages 表"的回调（真实链路靠它写 assistant）
        async with SessionLocal() as db:
            await SessionService(db).append(
                "s-task", task_id="tid-done", role=msg["role"], content=msg.get("content") or ""
            )

    runner = TaskRunner(SessionLocal)
    req = _req("s-task")
    history = await runner.prepare(req, "tid-done", new_session=True)
    await runner.job(req, "tid-done", None, None, on_message, history=history)

    async with SessionLocal() as db:
        task = await db.get(Task, "tid-done")
        assert task is not None
        assert task.status == "done"
        assert task.error is None

        answer = await db.scalar(select(Message).where(
            Message.task_id == "tid-done", Message.role == "assistant"
        ))
        assert isinstance(answer.usage_json, dict)
        roles = [m.role for m in (await db.execute(
            select(Message).where(Message.session_id == "s-task")
        )).scalars()]
    assert "user" in roles
    assert "assistant" in roles
    assert any(m.get("role") == "assistant" for m in collected)


@pytest.mark.asyncio(loop_scope="session")
async def test_task_failure_records_error(monkeypatch):
    async def boom(*args, **kwargs):
        raise RuntimeError("模型挂了")

    monkeypatch.setattr(ts, "run_main_agent", boom)

    runner = TaskRunner(SessionLocal)
    req = _req("s-err", "x")
    history = await runner.prepare(req, "tid-err", new_session=True)
    await runner.job(req, "tid-err", None, None, None, history=history)

    async with SessionLocal() as db:
        task = await db.get(Task, "tid-err")
        assert task is not None
        assert task.status == "error"
        assert "模型挂了" in (task.error or "")

async def test_tool_calls_save_only_metadata_without_mutating_live_call(db_session):
    sessions = SessionService(db_session)
    await sessions.ensure_session("jsonb")
    calls = [{"id": "a", "function": {"name": "search", "arguments": "{}"}}]
    await sessions.append("jsonb", role="assistant", content="检索中", tool_calls=calls)
    assert await db_session.scalar(select(Message.tool_calls)) == [
        {"id": "a", "type": "function", "function": {"name": "search"}},
    ]
    assert calls[0]["function"]["arguments"] == "{}"
    assert await sessions.get_history("jsonb") == []
    assert (await sessions.list_messages("jsonb"))["items"] == []


async def test_prepare_rolls_back_session_and_task_on_message_failure(monkeypatch, db_session):
    # 让第三步写入违反 NOT NULL 约束，检查前两步的 flush 没有提前提交。
    add = MessageRepository.add

    def invalid_message(repo, session_id, role, content, task_id):
        add(repo, session_id, role, None, task_id)

    monkeypatch.setattr(MessageRepository, "add", invalid_message)
    with pytest.raises(IntegrityError):
        await TaskRunner(SessionLocal).prepare(_req("rollback"), "broken", new_session=True)
    assert await db_session.get(Session, "rollback") is None
    assert await db_session.get(Task, "broken") is None
    assert await db_session.scalar(select(Message.id)) is None


async def test_restart_only_interrupts_running_tasks(db_session):
    runner = TaskRunner(SessionLocal)
    await runner.prepare(_req("restart"), "finished", new_session=True)
    svc = TaskService(db_session)
    await svc.finish_task("finished", "done")
    await runner.prepare(_req("restart"), "unfinished", new_session=False)
    await svc.interrupt_running()
    async with SessionLocal() as db:
        tasks = TaskService(db)
        assert await tasks.status("restart", "finished") == "done"
        assert await tasks.status("restart", "unfinished") == "interrupted"
        assert (await db.get(Task, "unfinished")).interrupt_reason == "restart"
        assert (await db.get(Task, "unfinished")).finished_at is not None

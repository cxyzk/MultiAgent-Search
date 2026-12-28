import asyncio
import json
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.db.models import Message, Task
from app.db.session import SessionLocal
from app.modules.chat.services import runner as service
from app.modules.chat.services.session import SessionService
from app.modules.chat.services.sse import sse_service
from app.modules.chat.services.task_manager import _active


async def wait_for_task(sid):
    if control := _active.get(sid):
        await asyncio.wait_for(control.job, 5)


async def test_retry_reuses_question_across_failures_and_refresh(client, monkeypatch):
    calls = []

    async def agent(query, deep_think, on_message, **kwargs):
        calls.append((query, deep_think))
        if len(calls) < 3:
            await on_message({"role": "assistant", "content": "未完成"})
            raise TimeoutError
        await on_message({"role": "assistant", "content": "回答"})
        return "回答"

    monkeypatch.setattr(service, "run_main_agent", agent)
    first = (await client.post("/api/task", json={"query": "你好", "deep_think": True})).json()
    sid, last = first["session_id"], first["task_id"]
    await wait_for_task(sid)
    base = f"/api/session/{sid}"
    async with SessionLocal() as db:
        original = await db.scalar(select(Message.id).where(Message.role == "user"))
    for _ in range(2):
        stream = sse_service.generate(sid)
        await anext(stream)
        try:
            url = f"{base}/tasks/{last}/retry"
            response = await client.post(url)
            assert response.status_code == 200
            new = response.json()["task_id"]
            assert new != last
            started = json.loads((await asyncio.wait_for(anext(stream), 2))[6:])
            assert started["last_id"] == last and started["task_id"] == new
            await wait_for_task(sid)
            assert (await client.post(url)).status_code == 409
            last = new
        finally:
            await stream.aclose()
    assert (await client.post(f"{base}/tasks/{last}/retry")).status_code == 409
    assert calls == [("你好", True)] * 3
    messages = (await client.get(f"{base}/messages")).json()["items"]
    assert [(m["content"], m["task_id"]) for m in messages] == [("你好", last), ("回答", last)]
    assert [t["status"] for t in (await client.get(f"{base}/tasks")).json()] == ["done", "error", "error"]
    async with SessionLocal() as db:
        assert (await db.scalars(select(Message.id).where(Message.role == "user"))).all() == [original]
        history = await SessionService(db).get_history(sid)
        assert [m["content"] for m in history] == ["你好", "回答"]


@pytest.mark.parametrize("reason, expected", [("restart", 200), ("user_stop", 409)])
async def test_retry_interrupted_task(client, mock_agent, reason, expected):
    sid = str(uuid4())
    async with SessionLocal.begin() as db:
        await SessionService(db).sessions.create(sid, "问题")
        db.add(Task(id="old", query="问题", status="interrupted", session_id=sid, interrupt_reason=reason))
        await db.flush()
        db.add(Message(session_id=sid, role="user", content="问题", task_id="old"))
    response = await client.post(f"/api/session/{sid}/tasks/old/retry")
    assert response.status_code == expected
    await wait_for_task(sid)

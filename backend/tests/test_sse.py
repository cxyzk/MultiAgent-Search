"""SSE 核心逻辑的单元测试。

注意：httpx 的 ASGITransport 无法流式读取"永不结束"的响应
（client.stream 会一直等 ASGI 应用完成），所以这里不测 HTTP 长连接，
而是直接测生成器和队列这两个核心组件。
长连接本身用 scripts/sse_smoke.py 对着真实服务手动验证。
"""
import asyncio

import pytest

from app.modules.chat.services.session import SessionService
from app.modules.chat.services.sse import sse_service


@pytest.mark.asyncio(loop_scope="session")
async def test_generate_emits_connected_then_data():
    gen = sse_service.generate("s-unit")
    # ① 连接建立后立刻吐一行（防代理攒包，见 README 的 vite 代理坑）
    first = await asyncio.wait_for(gen.__anext__(), 2)
    assert first == ": connected\n\n"

    await sse_service.push("s-unit", {"type": "result", "content": "ok"})
    second = await asyncio.wait_for(gen.__anext__(), 2)
    assert second.startswith("data: ")
    assert '"result"' in second

    await gen.aclose()


@pytest.mark.asyncio(loop_scope="session")
async def test_push_without_connection_is_dropped():
    """没有 SSE 连接时 push 不能抛异常（推送是尽力而为，任务只对落库负责）"""
    await sse_service.push("no-such-session", {"type": "token", "delta": "x"})


async def test_session_fanout_and_disconnect():
    a, b, other = [sse_service.generate(s) for s in ("same", "same", "other")]
    for stream in (a, b, other):
        await anext(stream)
    try:
        await sse_service.push("same", {"type": "token", "delta": "a"})
        assert await asyncio.wait_for(anext(a), 1) == await asyncio.wait_for(anext(b), 1)
        assert all(q.empty() for q in sse_service.sse_queues["other"])
        await a.aclose()
        assert len(sse_service.sse_queues["same"]) == 1
        for i in range(210):
            await sse_service.push("same", {"type": "token", "delta": str(i)})
        await sse_service.push("same", {"type": "result"})
        for _ in range(199):
            await anext(b)
        assert '"result"' in await asyncio.wait_for(anext(b), 1)
    finally:
        for stream in (a, b, other):
            await stream.aclose()
    assert "same" not in sse_service.sse_queues


async def test_two_tabs_receive_one_turn(client, monkeypatch):
    import json
    import uuid
    from app.modules.chat.services import runner as service

    release = asyncio.Event()

    async def agent(query, on_token, on_message, **kwargs):
        await asyncio.wait_for(release.wait(), 3)
        await on_token("ok")
        await on_message({"role": "assistant", "content": "ok"})
        return "ok"

    monkeypatch.setattr(service, "run_main_agent", agent)
    sid = str(uuid.uuid4())
    from app.db.session import SessionLocal
    async with SessionLocal() as db:
        await SessionService(db).ensure_session(sid)
    tabs = [sse_service.generate(sid) for _ in range(2)]
    for tab in tabs:
        await anext(tab)
    try:
        payload = {"session_id": sid, "query": "hello"}
        response = await client.post("/api/task", json=payload)
        assert response.status_code == 200
        assert (await client.post("/api/task", json=payload)).status_code == 409
        release.set()
        for tab in tabs:
            events = [json.loads((await asyncio.wait_for(anext(tab), 3))[6:]) for _ in range(3)]
            assert [e["type"] for e in events] == ["started", "token", "result"]
            assert events[0]["query"] == "hello"
            assert all(e["task_id"] == response.json()["task_id"] for e in events)
    finally:
        release.set()
        for tab in tabs:
            await tab.aclose()


async def test_first_question_before_stream(client, mock_agent):
    import json
    from uuid import UUID, uuid4
    from app.modules.chat.services.task_manager import _active

    assert (await client.post("/api/task", json={"query": "  "})).status_code == 422
    unknown = {"session_id": str(uuid4()), "query": "x"}
    assert (await client.post("/api/task", json=unknown)).status_code == 404
    assert (await client.get("/api/session")).json() == []

    response = await client.post("/api/task", json={"query": "first"})
    assert response.status_code == 200
    sid, tid = response.json()["session_id"], response.json()["task_id"]
    assert UUID(sid).version == 4
    first_message = (await client.get(f"/api/session/{sid}/messages")).json()["items"][0]
    assert first_message["content"] == "first"
    assert "reasoning" not in first_message
    assert "usage" not in first_message
    if sid in _active:
        await _active[sid].job
    stream = sse_service.generate(sid, tid)
    try:
        await anext(stream)
        events = [json.loads((await asyncio.wait_for(anext(stream), 2))[6:]) for _ in range(2)]
        assert [e["type"] for e in events] == ["started", "result"]
    finally:
        await stream.aclose()
    messages = (await client.get(f"/api/session/{sid}/messages")).json()["items"]
    assert messages[-1]["usage"]["total_tokens"] == 0
    assert "thinking_ms" not in messages[-1]["usage"]
    tasks = (await client.get(f"/api/session/{sid}/tasks")).json()
    assert tasks[0]["id"] == tid
    assert tasks[0]["status"] == "done"
    assert tasks[0]["error"] is None
    followup = await client.post("/api/task", json={"query": "again", "session_id": sid})
    assert followup.json()["session_id"] == sid
    assert followup.json()["task_id"] != tid
    if sid in _active:
        await _active[sid].job
    assert len((await client.get("/api/session")).json()) == 1


@pytest.mark.parametrize("partial", ["# 半截回答", ""])
async def test_user_stop_persists_partial_answer_and_broadcasts(client, monkeypatch, mock_agent, partial):
    import json
    from uuid import uuid4

    from app.modules.agent.utils.trace import trace_step
    from app.modules.chat.services import runner as service
    from app.modules.chat.services.task_manager import _active

    normal_agent = service.run_main_agent
    generating = asyncio.Event()
    cancelled = asyncio.Event()

    async def slow_agent(query, on_token, **kwargs):
        if partial:
            await on_token(partial)
        async with trace_step("main_agent", "search_agent"):
            async with trace_step("search_agent", "plan"):
                pass
            async with trace_step("search_agent", "search"):
                generating.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    cancelled.set()

    monkeypatch.setattr(service, "run_main_agent", slow_agent)
    response = await client.post("/api/task", json={"query": "stop me"})
    assert response.status_code == 200
    sid, tid = response.json()["session_id"], response.json()["task_id"]
    await asyncio.wait_for(generating.wait(), 2)
    trace_url = f"/api/session/{sid}/tasks/{tid}/trace"
    active_trace = (await client.get(trace_url)).json()
    assert active_trace["status"] == "running"
    assert [event["seq"] for event in active_trace["events"]] == [1, 2, 3, 4]
    assert active_trace["events"][-1]["status"] == "running"
    assert active_trace["events"][-1]["parent_step_id"] == active_trace["events"][0]["step_id"]
    assert (await client.get(f"/api/session/{sid}/tasks/missing/trace")).status_code == 404
    tabs = [sse_service.generate(sid, tid), sse_service.generate(sid)]
    for tab in tabs:
        await anext(tab)
    try:
        url = f"/api/session/{sid}/tasks/{tid}/stop"
        assert (await client.post(f"/api/session/{uuid4()}/tasks/{tid}/stop")).status_code == 404
        first, second = await asyncio.gather(client.post(url), client.post(url))
        expected = {"task_id": tid, "status": "interrupted"}
        assert first.json() == second.json() == expected
        assert cancelled.is_set()
        buffered_trace = []
        for tab in tabs:
            async with asyncio.timeout(2):
                async for frame in tab:
                    event = json.loads(frame[6:])
                    if event["type"] == "trace":
                        buffered_trace.append(event)
                    if event["type"] == "stopped":
                        assert event == {"type": "stopped", "task_id": tid, "content": partial}
                        break

        tasks = (await client.get(f"/api/session/{sid}/tasks")).json()
        assert tasks[0]["status"] == "interrupted"
        assert tasks[0]["interrupt_reason"] == "user_stop"
        assert sid not in sse_service.checkpoints
        assert tasks[0]["created_at"].endswith("Z")
        assert tasks[0]["finished_at"].endswith("Z")
        assert buffered_trace == active_trace["events"]
        assert (await client.get(trace_url)).json() == {**active_trace, "status": "interrupted"}
        messages = (await client.get(f"/api/session/{sid}/messages")).json()["items"]
        assert len(messages) == (2 if partial else 1)
        assert messages[0]["task_id"] == tid
        assert messages[0]["created_at"].endswith("Z")
        assert messages[0]["has_trace"] is True
        if partial:
            assert messages[-1]["content"] == partial
            assert messages[-1]["stopped"] is True

        monkeypatch.setattr(service, "run_main_agent", normal_agent)
        retry = await client.post("/api/task", json={"query": "continue", "session_id": sid})
        assert retry.status_code == 200
        if sid in _active:
            await _active[sid].job
        done_tid = retry.json()["task_id"]
        done = await client.post(f"/api/session/{sid}/tasks/{done_tid}/stop")
        assert done.json() == {"task_id": done_tid, "status": "done"}
    finally:
        for tab in tabs:
            await tab.aclose()


async def test_task_timeout_releases_session_and_reports_error(client, monkeypatch, mock_agent):
    import json

    from app.core.config import settings
    from app.modules.chat.services import runner as service
    from app.modules.chat.services.task_manager import _active

    mock = service.run_main_agent
    cancelled = asyncio.Event()

    async def slow_agent(*args, **kwargs):
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    monkeypatch.setattr(settings, "agent_task_timeout", 0.05)
    monkeypatch.setattr(service, "run_main_agent", slow_agent)
    submitted = (await client.post("/api/task", json={"query": "slow"})).json()
    sid, tid = submitted["session_id"], submitted["task_id"]
    stream = sse_service.generate(sid, tid)
    try:
        await anext(stream)
        assert '"started"' in await asyncio.wait_for(anext(stream), 2)
        event = json.loads((await asyncio.wait_for(anext(stream), 2))[6:])
        assert event == {"type": "error", "task_id": tid, "error": "任务执行超时"}
        assert cancelled.is_set()
        tasks = (await client.get(f"/api/session/{sid}/tasks")).json()
        assert tasks[0]["status"] == "error"
        assert sid not in sse_service.checkpoints
        assert tasks[0]["finished_at"] is not None

        monkeypatch.setattr(settings, "agent_task_timeout", 2)
        monkeypatch.setattr(service, "run_main_agent", mock)
        next_task = await client.post("/api/task", json={"query": "retry", "session_id": sid})
        assert next_task.status_code == 200
        if sid in _active:
            await _active[sid].job
    finally:
        await stream.aclose()

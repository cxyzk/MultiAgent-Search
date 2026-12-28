from datetime import UTC, datetime, timedelta

from app.core.agent_budget import AgentBudget
from app.core.context import current_task, current_user
from app.db.models import Message, Session, Task, User
from app.db.session import SessionLocal
from app.modules.agent import graph
from app.modules.chat.services.task_manager import _active
from app.modules.agent.final_answer import final_request
from app.modules.memory.tools.personal import memory_tool
from app.modules.memory.services.context import with_personal_memory
from app.modules.memory.services.previous import YOUNG_TURNS, last_session_context


async def _session(db, session_id, title, *, owner_id=None, answered=True, age=0):
    owner_id = current_user.get().id if owner_id is None else owner_id
    db.add(Session(id=session_id, owner_id=owner_id, title=title,
                   updated_at=datetime.now(UTC) - timedelta(minutes=age)))
    await db.flush()
    if not answered:
        return
    db.add(Task(id=f"{session_id}-task", session_id=session_id, status="done", query=title))
    await db.flush()
    db.add(Message(session_id=session_id, task_id=f"{session_id}-task", role="user", content=title))
    db.add(Message(session_id=session_id, task_id=f"{session_id}-task",
                   role="assistant", content=f"{title}的结论"))


async def test_last_session_skips_empty_and_current(db_session):
    await _session(db_session, "older", "令牌桶限流", age=3)
    await _session(db_session, "empty", "空会话", answered=False, age=1)
    await _session(db_session, "current", "新问题", answered=False, age=0)
    await db_session.commit()
    token = current_task.set({"session_id": "current"})
    try:
        messages, remaining = await last_session_context(SessionLocal, 2000)
        text = messages[0]["content"]
        assert "上次会话" in text and "令牌桶限流" in text and "令牌桶限流的结论" in text
        assert "+00:00" not in text and "UTC" not in text
        assert "空会话" not in text and remaining < 2000
        other = current_user.set(User(id=999999, email="other@example.org"))
        try:
            assert await last_session_context(SessionLocal, 2000) == ([], 2000)
        finally:
            current_user.reset(other)
    finally:
        current_task.reset(token)


async def test_last_session_stops_after_young_turns(db_session):
    await _session(db_session, "past", "缓存穿透", age=2)
    await _session(db_session, "current", "继续聊", answered=False)
    for index in range(YOUNG_TURNS):
        task_id = f"current-{index}"
        db_session.add(Task(id=task_id, session_id="current", status="done", query=f"问{index}"))
        await db_session.flush()
        db_session.add(Message(session_id="current", task_id=task_id, role="user", content=f"问{index}"))
        db_session.add(Message(session_id="current", task_id=task_id, role="assistant", content=f"答{index}"))
    await db_session.commit()
    token = current_task.set({"session_id": "current"})
    try:
        assert await last_session_context(SessionLocal, 2000) == ([], 2000)
    finally:
        current_task.reset(token)


async def test_new_chat_receives_previous_digest(client, monkeypatch):
    captured = []

    async def model(messages, tools, on_token, **kwargs):
        captured.append(messages)
        text = "先看令牌桶" if messages[-1]["content"] == "讲一下令牌桶" else "接着上次"
        return text, [], {"role": "assistant", "content": text}

    monkeypatch.setattr(graph, "_call_model", model)
    first = (await client.post("/api/task", json={"query": "讲一下令牌桶"})).json()
    if control := _active.get(first["session_id"]):
        await control.job
    second = (await client.post(
        "/api/task", json={"query": "继续"}, headers={"X-Timezone": "Asia/Shanghai"},
    )).json()
    if control := _active.get(second["session_id"]):
        await control.job
    history = captured[-1]
    digest = next(m["content"] for m in history if m["role"] == "assistant" and m["content"].startswith("上次会话"))
    assert "讲一下令牌桶" in digest and "先看令牌桶" in digest
    assert "Asia/Shanghai" not in digest and "UTC" not in digest and "+00:00" not in digest
    follow = (await client.post("/api/task", json={"session_id": second["session_id"], "query": "刚才那个方案呢"})).json()
    if control := _active.get(follow["session_id"]):
        await control.job
    digest = next(m["content"] for m in captured[-1] if m["role"] == "assistant" and m["content"].startswith("上次会话"))
    assert "令牌桶" in digest


async def test_disabled_memory_hides_previous_session(client, monkeypatch):
    async def model(messages, tools, on_token, **kwargs):
        captured.append(messages)
        return "好", [], {"role": "assistant", "content": "好"}

    captured = []
    monkeypatch.setattr(graph, "_call_model", model)
    first = (await client.post("/api/task", json={"query": "讲一下缓存"})).json()
    if control := _active.get(first["session_id"]):
        await control.job
    await client.put("/api/memories/settings", json={"enabled": False})
    second = (await client.post("/api/task", json={"query": "继续"})).json()
    if control := _active.get(second["session_id"]):
        await control.job
    assert all(not m.get("content", "").startswith("上次会话") for m in captured[-1])
    await client.put("/api/memories/settings", json={"enabled": True})


async def test_previous_digest_keeps_personal_prefix(db_session):
    await _session(db_session, "past", "限流方案", age=1)
    await _session(db_session, "current", "新会话", answered=False)
    await db_session.commit()
    await memory_tool("我喜欢中文")(text="请用中文回答。")
    load = with_personal_memory(SessionLocal, [])
    token = current_task.set({"session_id": "current"})
    try:
        history = await load(2400, AgentBudget())
        assert history[0]["content"].startswith("账号记忆")
        assert history[1]["content"].startswith("上次会话")
        assert "限流方案" in history[1]["content"]
    finally:
        current_task.reset(token)


def test_final_answer_keeps_previous_session_digest():
    request, _ = final_request([
        {"role": "system", "content": "调度"},
        {"role": "assistant", "content": "上次会话（仅供参考）\n最近提问：讲一下令牌桶"},
        {"role": "user", "content": "继续"},
    ])
    assert "令牌桶" in request[1]["content"]
    assert "调度" not in request[1]["content"]

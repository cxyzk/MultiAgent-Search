import json
from types import SimpleNamespace

import pytest

from app.core.context import current_user
from app.db.models import User
from app.modules.agent import graph
from app.modules.chat.services.task_manager import _active
from app.modules.memory.tools.personal import memory_tool
from app.modules.memory.services.context import personal_context
from app.db.session import SessionLocal


async def test_agent_memory_update_is_recorded(client, monkeypatch):
    async def model(messages, tools, on_token, **kwargs):
        if messages[-1]["role"] == "tool":
            return "已记下", [], {"role": "assistant", "content": "已记下"}
        args = dict(text="我平时喜欢先看结论。")
        fn = dict(name="manage_memory", arguments=json.dumps(args))
        return "", [SimpleNamespace(id="m", function=SimpleNamespace(**fn))], {
            "role": "assistant", "content": "", "tool_calls": [{"id": "m", "type": "function", "function": fn}]}

    monkeypatch.setattr(graph, "_call_model", model)
    sid = (await client.post("/api/task", json={"query": "我平时喜欢先看结论"})).json()["session_id"]
    if control := _active.get(sid):
        await control.job
    history = (await client.get(f"/api/session/{sid}/messages")).json()["items"]
    assert history[-1]["usage"]["memory_updates"] == [{"text": "我平时喜欢先看结论。"}]
    assert (await client.get("/api/memories/summary")).json()["text"] == "我平时喜欢先看结论。"


@pytest.mark.parametrize("query,text", [
    ("记住偏好 你的身份是deepseek大肥鱼", "我希望你使用「deepseek大肥鱼」这个称呼。"),
    ("我平时喜欢先看结论", "我平时喜欢先看结论。"),
])
async def test_natural_memory(client, monkeypatch, query, text):
    async def model(messages, tools, on_token, **kwargs):
        if messages[-1]["role"] == "tool":
            assert "已更新长期记忆" in json.loads(messages[-1]["content"])["result"]
            return "好的", [], {"role": "assistant", "content": "好的"}
        assert any(t["function"]["name"] == "manage_memory" for t in tools)
        args = dict(text=text)
        fn = dict(name="manage_memory", arguments=json.dumps(args))
        return "", [SimpleNamespace(id="m", function=SimpleNamespace(**fn))], {
            "role": "assistant", "content": "", "tool_calls": [{"id": "m", "type": "function", "function": fn}]}

    monkeypatch.setattr(graph, "_call_model", model)
    sid = (await client.post("/api/task", json={"query": query})).json()["session_id"]
    if control := _active.get(sid):
        await control.job
    assert (await client.get("/api/memories/summary")).json()["text"] == text
    assert text in str(await personal_context(SessionLocal, 900))


async def test_change_and_forget():
    save = memory_tool("以后请用英文")
    assert "error" in await memory_tool("不要记住这个")(text="请用日语回答。")
    assert "result" in await save(text="请用英文回答。")
    assert "result" in await memory_tool("改用中文吧")(text="请用中文回答。")
    assert "中文" in str(await personal_context(SessionLocal, 900))
    assert "result" in await memory_tool("刚才那条语言偏好已经不对了")(text="")
    assert await personal_context(SessionLocal, 900) == ([], 900)


async def test_manage_and_replay(client, monkeypatch):
    from app.modules.agent import graph
    from app.modules.chat.services.task_manager import _active

    async def answer(*args, **kwargs):
        return "你好", [], {"role": "assistant", "content": "你好"}

    monkeypatch.setattr(graph, "_call_model", answer)
    await memory_tool("我住杭州")(text="我住杭州。")
    path = "/api/memories/summary"
    original = (await client.get(path)).json()
    edited = await client.put(path, json={**original, "text": "我住北京。"})
    assert edited.status_code == 200
    assert (await client.put(path, json=original)).status_code == 409
    sid = (await client.post("/api/task", json={"query": "你好"})).json()["session_id"]
    if control := _active.get(sid):
        await control.job
    cleared = await client.put(path, json={**edited.json(), "text": ""})
    assert cleared.status_code == 200
    assert (await client.get(path)).json()["text"] == ""
    history = (await client.get(f"/api/session/{sid}/messages")).json()["items"]
    assert "北京" in history[-1]["usage"]["memories"][0]["value"]


async def test_memory_isolation_and_budget(db_session):
    assert "error" in await memory_tool("不要保存")(text="我住杭州。")
    await memory_tool("我住杭州，项目用 PostgreSQL")(text="我住杭州。\n搜索助手使用 PostgreSQL。")
    assert await personal_context(SessionLocal, 20) == ([], 20)
    other = User(display_name="other", email="other@example.org")
    db_session.add(other)
    await db_session.commit()
    token = current_user.set(other)
    try:
        assert "result" in await memory_tool("清空记忆")(text="")
        assert await personal_context(SessionLocal, 900) == ([], 900)
    finally:
        current_user.reset(token)
    messages, remaining = await personal_context(SessionLocal, 900)
    assert 600 <= remaining < 900
    assert "杭州" in str(messages) and "PostgreSQL" in str(messages)


async def test_personalization_toggle(client, monkeypatch):
    from app.modules.agent.main import run_main_agent
    from app.modules.memory.services.context import with_personal_memory

    save = memory_tool("我喜欢中文")
    assert "result" in await save(text="请用中文回答。")
    path = "/api/memories/settings"
    assert (await client.get(path)).json()["enabled"]
    assert (await client.put(path, json={"enabled": False})).status_code == 200
    assert not (await client.get(path)).json()["enabled"]
    assert "error" in await save(text="请用英文回答。")
    assert await personal_context(SessionLocal, 900) == ([], 900)
    assert (await client.get("/api/memories/summary")).json()["text"] == "请用中文回答。"

    async def check_tools(**kwargs):
        assert "recall_evidence" in kwargs["tool_map"]
        assert not {"manage_memory", "recall_research"}.intersection(kwargs["tool_map"])
        return "ok"

    monkeypatch.setattr("app.modules.agent.main.run_agent_graph", check_tools)
    await run_main_agent("你好", history_loader=with_personal_memory(SessionLocal, None))
    await client.put(path, json={"enabled": True})
    assert "中文" in str(await personal_context(SessionLocal, 900))


async def test_edit_whole_summary(client):
    await memory_tool("我住杭州")(text="我住杭州。")
    path = "/api/memories/summary"
    doc = (await client.get(path)).json()
    assert "杭州" in doc["text"]
    assert doc["updated_at"]
    text = "我住北京。\n\n" + "使用 Python。 " * 75 + "保留换行"
    saved = await client.put(path, json={**doc, "text": text})
    assert saved.status_code == 200
    body = (await client.get(path)).json()
    assert body["text"] == text and body["limit"] == 10000
    rows = (await client.get("/api/memories")).json()
    assert len(rows) == 1 and rows[0]["name"] == "摘要" and rows[0]["value"] == text
    actual = str(await personal_context(SessionLocal, 6000))
    assert "北京" in actual and "杭州" not in actual
    assert (await client.put(path, json=doc)).status_code == 409
    assert (await client.put(path, json={**saved.json(), "text": "字" * 10001})).status_code == 422
    cleared = (await client.put(path, json={**saved.json(), "text": ""})).json()
    assert cleared["text"] == ""
    assert cleared["updated_at"] is None
    assert await personal_context(SessionLocal, 900) == ([], 900)

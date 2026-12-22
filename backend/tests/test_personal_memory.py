import json
from types import SimpleNamespace

import pytest

from app.core.context import current_user
from app.db.models import User
from app.modules.agent import graph
from app.modules.chat.task_manager import _active
from app.modules.memory.personal import memory_tool, personal_context
from app.db.session import SessionLocal


@pytest.mark.parametrize("query,name,value", [
    ("记住偏好 你的身份是deepseek大肥鱼", "助手昵称", "deepseek大肥鱼"),
    ("我平时喜欢先看结论", "回答结构", "先看结论"),
])
async def test_natural_memory(client, monkeypatch, query, name, value):
    async def model(messages, tools, on_token, **kwargs):
        if messages[-1]["role"] == "tool":
            assert "已记住" in json.loads(messages[-1]["content"])["result"]
            return "好的", [], {"role": "assistant", "content": "好的"}
        assert any(t["function"]["name"] == "manage_memory" for t in tools)
        args = dict(action="记住", kind="偏好", name=name, value=value, evidence=query)
        fn = dict(name="manage_memory", arguments=json.dumps(args))
        return "", [SimpleNamespace(id="m", function=SimpleNamespace(**fn))], {
            "role": "assistant", "content": "", "tool_calls": [{"id": "m", "type": "function", "function": fn}]}

    monkeypatch.setattr(graph, "_call_model", model)
    sid = (await client.post("/api/task", json={"query": query})).json()["session_id"]
    if control := _active.get(sid):
        await control.job
    row, = (await client.get("/api/memories")).json()
    assert row["value"] == value
    assert value in str(await personal_context(SessionLocal, 900))


async def test_change_and_forget():
    async def change(query, action, value="", evidence=None):
        return await memory_tool(query)(action=action, kind="偏好", name="语言", value=value, evidence=evidence or query)

    assert "error" in await change("这次用日语", "记住", "日语")
    assert "error" in await change("你好", "记住", "日语", "以前用日语")
    assert "result" in await change("以后请用英文", "记住", "英文")
    assert "result" in await change("改用中文吧", "更新", "中文")
    assert "error" in await change("我喜欢中文", "忘记")
    assert "中文" in str(await personal_context(SessionLocal, 900))
    assert "result" in await change("忘记语言设置", "忘记")
    assert await personal_context(SessionLocal, 900) == ([], 900)


async def test_manage_and_replay(client, monkeypatch):
    from app.modules.agent import graph
    from app.modules.chat.task_manager import _active

    async def answer(*args, **kwargs):
        return "你好", [], {"role": "assistant", "content": "你好"}

    monkeypatch.setattr(graph, "_call_model", answer)
    await memory_tool("我住杭州")(action="记住", kind="事实", name="所在地", value="杭州", evidence="我住杭州")
    path = "/api/memories"
    original, = (await client.get(path)).json()
    edited = await client.patch(path, json={**original, "value": "北京"})
    assert edited.status_code == 200
    assert (await client.patch(path, json=original)).status_code == 409
    assert (await client.patch(path, json={**edited.json(), "value": " "})).status_code == 422
    sid = (await client.post("/api/task", json={"query": "你好"})).json()["session_id"]
    if control := _active.get(sid):
        await control.job
    key = edited.json()
    del key["value"]
    assert (await client.request("DELETE", path, json=key)).status_code == 204
    assert (await client.get(path)).json() == []
    history = (await client.get(f"/api/session/{sid}/messages")).json()
    assert history[-1]["usage"]["memories"][0]["value"] == "北京"


async def test_memory_isolation_and_budget(db_session):
    async def send(query):
        action, kind = query[:2], query[2:].split()[0]
        name, _, value = query.split(maxsplit=1)[1].partition("=")
        result = await memory_tool(query)(action=action, kind=kind, name=name, value=value, evidence=query)
        return "未更改" if "error" in result else result["result"]

    assert "未更改" in await send("更新事实 所在地=杭州")
    await send("记住事实 所在地=杭州")
    await send("记住项目背景 搜索助手=使用 PostgreSQL")
    assert await personal_context(SessionLocal, 20) == ([], 20)
    other = User(display_name="other", email="other@example.org")
    db_session.add(other)
    await db_session.commit()
    token = current_user.set(other)
    try:
        assert "未更改" in await send("忘记事实 所在地")
        assert await personal_context(SessionLocal, 900) == ([], 900)
    finally:
        current_user.reset(token)
    messages, remaining = await personal_context(SessionLocal, 900)
    assert 600 <= remaining < 900
    assert "杭州" in str(messages) and "PostgreSQL" in str(messages)


async def test_personalization_toggle(client, monkeypatch):
    from app.modules.agent.main import run_main_agent
    from app.modules.memory.personal import with_personal_memory

    key = dict(action="记住", kind="偏好", name="语言", value="中文", evidence="我喜欢中文")
    save = memory_tool("我喜欢中文")
    assert "result" in await save(**key)
    path = "/api/memories/settings"
    assert (await client.get(path)).json()["enabled"]
    assert (await client.put(path, json={"enabled": False})).status_code == 200
    assert not (await client.get(path)).json()["enabled"]
    assert "error" in await save(**dict(key, name="格式"))
    assert await personal_context(SessionLocal, 900) == ([], 900)
    assert len((await client.get("/api/memories")).json()) == 1

    async def check_tools(**kwargs):
        assert "recall_evidence" in kwargs["tool_map"]
        assert not {"manage_memory", "recall_research"}.intersection(kwargs["tool_map"])
        return "ok"

    monkeypatch.setattr("app.modules.agent.main.run_agent_graph", check_tools)
    await run_main_agent("你好", history_loader=with_personal_memory(SessionLocal, None))
    await client.put(path, json={"enabled": True})
    assert "中文" in str(await personal_context(SessionLocal, 900))


async def test_edit_whole_summary(client):
    await memory_tool("我住杭州")(action="记住", kind="事实", name="所在地", value="杭州", evidence="我住杭州")
    path = "/api/memories/summary"
    doc = (await client.get(path)).json()
    assert "杭州" in doc["text"]
    assert doc["updated_at"]
    text = "我住北京。\n\n" + "使用 Python。 " * 75 + "保留换行"
    saved = await client.put(path, json={**doc, "text": text})
    assert saved.status_code == 200
    assert (await client.get(path)).json()["text"] == text
    actual = str(await personal_context(SessionLocal, 6000))
    assert "北京" in actual and "杭州" not in actual
    assert (await client.put(path, json=doc)).status_code == 409
    cleared = (await client.put(path, json={**saved.json(), "text": ""})).json()
    assert cleared["text"] == ""
    assert cleared["updated_at"] is None
    assert await personal_context(SessionLocal, 900) == ([], 900)

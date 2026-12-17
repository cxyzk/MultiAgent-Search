import json
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.core.context import current_task, current_user
from app.db.models import Message, User
from app.db.session import SessionLocal
from app.modules.agent import graph, main
from app.modules.chat.router import _active
from app.modules.memory.evidence import recall_evidence, reference_urls


def test_reference_list_takes_priority_over_inline_mentions():
    answer = """参见 [甲](https://example.org/a)。

**参考来源：**
1. [乙](https://example.org/b)
2. [甲](https://example.org/a#details)
"""
    assert reference_urls(answer) == ["https://example.org/b", "https://example.org/a#details"]
    assert reference_urls("来源： https://example.org/report。") == ["https://example.org/report"]


async def submit(client, **payload):
    response = await client.post("/api/task", json=payload)
    assert response.status_code == 200
    task = response.json()
    control = _active.get(task["session_id"])
    if control:
        await control.job
    return task


@pytest.mark.parametrize("legacy", [False, True])
async def test_recall_uses_display_order_with_web_search_disabled(client, monkeypatch, legacy):
    a = {"url": "https://example.org/a", "title": "甲", "content": "客流增长 17%"}
    b = {"url": "https://example.org/b", "title": "乙", "content": "另一组数据"}
    answer = "## 参考来源\n1. [乙](https://example.org/b)\n2. [甲](https://example.org/a)"
    searches = []

    async def search(query, **kwargs):
        searches.append(query)
        return {"sources": [a, b]}

    async def model(messages, tools, on_token, **kwargs):
        if messages[-1]["role"] == "tool":
            result = json.loads(messages[-1]["content"])
            text = answer if len(result["sources"]) == 2 else result["sources"][0]["content"]
            return text, [], {"role": "assistant", "content": text}
        if messages[-1]["content"] == "查客流":
            name, args = "search_agent", {"query": "客流"}
        else:
            names = {tool["function"]["name"] for tool in tools}
            assert "recall_evidence" in names and "fetch_url" not in names and "search_agent" not in names
            name, args = "recall_evidence", {"source_number": 2}
        function = {"name": name, "arguments": json.dumps(args)}
        call = SimpleNamespace(id="call", function=SimpleNamespace(**function))
        return "", [call], {"role": "assistant", "content": "", "tool_calls": [
            {"id": "call", "type": "function", "function": function},
        ]}

    monkeypatch.setattr(main, "run_search_agent", search)
    monkeypatch.setattr(graph, "_call_model", model)
    first = await submit(client, query="查客流", web_search=True)
    sid = first["session_id"]
    async with SessionLocal.begin() as db:
        saved = await db.scalar(select(Message).where(Message.task_id == first["task_id"], Message.content == answer))
        assert saved.reference_urls == [b["url"], a["url"]]
        if legacy:
            saved.reference_urls = None

    token = current_task.set({"session_id": sid})
    try:
        assert (await recall_evidence(query="客流"))["sources"][0]["url"] == a["url"]
        assert not (await recall_evidence(source_number=3))["sources"]
        other = current_user.set(User(id=999999))
        try:
            assert not (await recall_evidence(source_number=2))["sources"]
        finally:
            current_user.reset(other)
    finally:
        current_task.reset(token)

    second = await submit(client, session_id=sid, query="刚才第二个来源怎么说？", web_search=False)
    messages = (await client.get(f"/api/session/{sid}/messages")).json()
    assert messages[-1]["content"] == a["content"]
    trace = (await client.get(f"/api/session/{sid}/tasks/{second['task_id']}/trace")).json()
    assert trace["events"][-1]["step"] == "recall_evidence"
    assert trace["events"][-1]["count"] == 1
    assert searches == ["客流"]
    token = current_task.set({"session_id": sid})
    try:
        first_source = await recall_evidence(source_number=1)
        assert first_source["sources"][0]["url"] == b["url"]
        assert first_source["reference_order"][1]["url"] == a["url"]
    finally:
        current_task.reset(token)
    other_session = await submit(client, query="查客流", web_search=True)
    async with SessionLocal.begin() as db:
        message = await db.scalar(select(Message).where(
            Message.task_id == other_session["task_id"], Message.role == "tool",
        ))
        message.content = json.dumps({"sources": [dict(a, content="不同会话的内容")]})
    token = current_task.set({"session_id": sid})
    try:
        assert (await recall_evidence(source_number=2))["sources"][0]["content"] == a["content"]
    finally:
        current_task.reset(token)

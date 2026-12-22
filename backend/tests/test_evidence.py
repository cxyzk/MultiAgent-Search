import json
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.core.context import current_task, current_user
from app.db.models import Message, User
from app.db.session import SessionLocal
from app.modules.agent import graph, main
from app.modules.chat.task_manager import _active
from app.modules.memory.evidence import recall_evidence, reference_urls
from app.modules.memory.research import recall_research
from app.modules.knowledge.retrieval import embedding


async def test_semantic_recall_and_keyword_fallback(monkeypatch, db_session):
    from app.db.models import Task, Session

    db_session.add(Session(id="past", owner_id=current_user.get().id))
    await db_session.flush()
    for key, query in [("car", "新能源汽车"), ("other", "稻米种植"), ("private", "记住事实 地址=杭州"),
                       ("failed", "未完成")]:
        db_session.add(Task(id=key, query=query, session_id="past", status="error" if key == "failed" else "done"))
        await db_session.flush()
        db_session.add(Message(task_id=key, session_id="past", role="assistant", content="研究结论"))
    await db_session.commit()
    calls = []

    async def vectors(texts):
        calls.extend(texts)
        return [[1, 0] if "汽车" in t or "EV" in t else [0, 1] for t in texts]

    async def unavailable(texts):
        raise TimeoutError

    monkeypatch.setattr(embedding, "embedding_enabled", lambda: True)
    monkeypatch.setattr(embedding, "embed", vectors)
    token = current_task.set({"session_id": "next"})
    try:
        result = await recall_research(query="EV")
        assert len(calls) == 3 and "杭州" not in str(calls) and "未完成" not in str(calls)
        assert result["mode"] == "semantic"
        assert [t["task_id"] for t in result["tasks"]] == ["car"]
        monkeypatch.setattr(embedding, "embed", unavailable)
        result = await recall_research(query="稻米种植")
        assert result["mode"] == "keywords" and result["tasks"][0]["task_id"] == "other"
        assert not (await recall_research(query="astronomy"))["tasks"]
    finally:
        current_task.reset(token)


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
        return {"results": [a, b]}

    async def model(messages, tools, on_token, **kwargs):
        if messages[-1]["role"] == "tool":
            result = json.loads(messages[-1]["content"])
            text = answer if "results" in result else result["sources"][0]["content"]
            return text, [], {"role": "assistant", "content": text}
        if messages[-1]["content"] == "查客流":
            name, args = "tavily_search", {"query": "客流"}
        else:
            names = {tool["function"]["name"] for tool in tools}
            assert "recall_evidence" in names
            assert names.isdisjoint({"fetch_url", "tavily_search", "search_agent"})
            name, args = "recall_evidence", {"source_number": 2}
        function = {"name": name, "arguments": json.dumps(args)}
        call = SimpleNamespace(id="call", function=SimpleNamespace(**function))
        return "", [call], {"role": "assistant", "content": "", "tool_calls": [
            {"id": "call", "type": "function", "function": function},
        ]}

    monkeypatch.setattr(main, "tavily_search", search)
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
        assert not (await recall_research())["tasks"]
        new = current_task.set({"session_id": "new-chat"})
        try:
            result = (await recall_research())["tasks"][0]
            assert result["task_id"] == first["task_id"]
            assert result["sources"] == [
                {"number": 1, "url": b["url"], "excerpt": b["content"]},
                {"number": 2, "url": a["url"], "excerpt": a["content"]},
            ]
            other_user = current_user.set(User(id=999999))
            try:
                assert not (await recall_research(task_id=first["task_id"]))["tasks"]
            finally:
                current_user.reset(other_user)
        finally:
            current_task.reset(new)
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

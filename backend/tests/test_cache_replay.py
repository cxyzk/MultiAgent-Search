import json
import pytest
from app.modules.memory.services import history as service
from app.core.agent_budget import AgentBudget
from app.core.config import settings
from app.db.models import Message
from app.db.session import SessionLocal
from app.modules.agent import graph
from app.modules.chat.services.session import SessionService
from app.modules.memory.services.history import load_history
from app.modules.memory.utils.context import estimate_tokens, MESSAGE_OVERHEAD


@pytest.mark.parametrize("percent,expected", [(100, 10), (65, 4)])
async def test_replay_buffer_preserves_turns(db_session, monkeypatch, percent, expected):
    monkeypatch.setattr(service, "COMPACT_PERCENT", percent)
    await SessionService(db_session).ensure_session("cache")
    monkeypatch.setattr(settings, "agent_summary_tokens", 180)
    compressed = []
    calls = 0

    async def model(messages, *args, **kwargs):
        nonlocal calls
        calls += 1
        data = json.loads(messages[-1]["content"])
        compressed.extend(t[0]["content"] for t in data["turns"])
        return json.dumps(dict(goal="travel", constraints=[], decisions=[], open_questions=[],
                               summary="budget 5000")), [], {}

    monkeypatch.setattr(graph, "_call_model", model)
    for n in range(30):
        for role, value in (("user", str(n)), ("assistant", "文" * 100)):
            db_session.add(Message(session_id="cache", role=role, content=value))
        await db_session.commit()
        history = await load_history(SessionLocal, "cache", 1200, AgentBudget())
        assert compressed + [m["content"] for m in history if m["role"] == "user"] == list(map(str, range(n + 1)))
        assert sum(estimate_tokens(m["content"]) + MESSAGE_OVERHEAD for m in history) <= 1200
        assert history[-2]["content"] == str(n)
    print("replay47", percent, calls)
    assert calls == expected


async def test_snapshot_keeps_prefix_and_removes_deleted_data():
    from app.core.context import current_task
    from app.modules.memory.tools.personal import memory_tool
    from app.modules.memory.services.context import with_personal_memory

    history = [{"role": "user", "content": "问题"}, {"role": "assistant", "content": "回答"}]
    load = with_personal_memory(SessionLocal, history)
    token = current_task.set({"session_id": "snapshot-test"})
    try:
        await memory_tool("我住杭州")(text="我住杭州。")
        first = await load(2400, AgentBudget())
        await memory_tool("我喜欢中文")(text="我住杭州。\n请用中文回答。")
        second = await load(2400, AgentBudget())
        assert "杭州" in second[0]["content"] and "中文" in second[0]["content"]
        assert second[1:] == first[1:]
        await memory_tool("忘记城市")(text="请用中文回答。")
        third = await load(2400, AgentBudget())
        assert "杭州" not in str(third) and "中文" in str(third)
    finally:
        current_task.reset(token)


def test_search_replay_preserves_evidence():
    from app.modules.agent.subagents.search import Source, assessment_source

    body = "甲" * 2000 + "target 72%" + "乙" * 2000 + "结尾"
    source = Source(title="report", url="https://example.org/report", content=body)
    review = assessment_source(source, "target")
    assert "target 72%" in review["content"] and review["content"].endswith("结尾")
    assert source.content == body and review["url"] == str(source.url)
    assert len(review["content"]) <= 882
    print("search replay", len(body), len(review["content"]))

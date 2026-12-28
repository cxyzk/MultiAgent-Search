import json

from app.core.agent_budget import AgentBudget
from app.core.config import settings
from app.db.models import Message, Task, SessionMemory
from app.db.session import SessionLocal
from app.modules.agent import graph
from app.modules.memory.services.history import load_history
from app.modules.agent import main
from app.modules.chat.services.session import SessionService
from app.modules.memory.utils.context import MESSAGE_OVERHEAD, OMISSION, estimate_tokens, fit_history


async def test_history_reads_complete_turns_across_batches(db_session, monkeypatch):
    service = SessionService(db_session)
    await service.ensure_session("history")
    for index in range(30):
        for role in ("user", "assistant"):
            db_session.add(Message(session_id="history", role=role, content=f"{role}-{index}"))
    for status in ("done", "interrupted", "error", "running"):
        db_session.add(Task(id=status, session_id="history", status=status, query="question"))
        await db_session.flush()
        for role in ("user", "assistant"):
            db_session.add(Message(session_id="history", task_id=status, role=role, content=status))
    await db_session.commit()
    history = await service.get_history("history")
    assert len(history) == 62
    assert history[0]["content"] == "user-0"
    assert history[-1]["content"] == "done"
    monkeypatch.setattr(settings, "agent_history_tokens", 20)
    assert await service.get_history("history") == history[-2:]


async def test_long_report_preserves_original_and_limits_followup(db_session):
    service = SessionService(db_session)
    await service.ensure_session("report")
    report = "开头" + "调研内容🌏" * 10000 + "结论"
    await service.append("report", "user", "生成报告")
    await service.append("report", "assistant", report)
    history = await service.get_history("report")
    assert history[0]["content"] == "生成报告"
    excerpt = history[1]["content"]
    assert excerpt.startswith("开头") and excerpt.endswith("结论")
    assert OMISSION in excerpt and "�" not in excerpt
    assert sum(estimate_tokens(m["content"]) + MESSAGE_OVERHEAD for m in history) <= settings.agent_history_tokens
    assert (await service.list_messages("report"))["items"][-1]["content"] == report


async def test_main_reserves_context_for_query_tools_and_answer(monkeypatch):
    captured = {}

    async def capture(**kwargs):
        captured.update(kwargs)
        return "ok"

    monkeypatch.setattr(main, "run_agent_graph", capture)
    monkeypatch.setattr(settings, "agent_context_tokens", 20000)
    monkeypatch.setattr(settings, "agent_tool_reserve_tokens", 12000)
    monkeypatch.setattr(settings, "agent_answer_reserve_tokens", 4000)
    history = [{"role": "user", "content": "问题"}, {"role": "assistant", "content": "答复"}]
    await main.run_main_agent("继续", history=history)
    assert captured["history"] == history
    query = "长问题" * 1500
    await main.run_main_agent(query, history=history)
    assert captured["query"] == query and captured["history"] == []
    assert fit_history(history, 1) == []


async def test_rolling_summary_reuses_cursor_and_applies_corrections(db_session, monkeypatch):
    svc = SessionService(db_session)
    await svc.ensure_session("travel")
    monkeypatch.setattr(settings, "agent_history_tokens", 900)
    batches = []
    received = []

    async def model(messages, tools, on_token, agent_name, **kwargs):
        if agent_name == "session_summary":
            data = json.loads(messages[-1]["content"])
            batches.append(data)
            goal = "旅游计划"
            price = "8000" if data["previous"] else "5000"
            state = dict(goal=goal, constraints=["上海出发", price], decisions=[], open_questions=[], summary="")
            return json.dumps(state), [], {}
        received.append(messages)
        return "ok", [], {"role": "assistant", "content": "ok"}

    monkeypatch.setattr(graph, "_call_model", model)

    async def add_turns(first, count):
        for n in range(count):
            question = first if n == 0 else f"选项 {n}"
            db_session.add(Message(session_id="travel", role="user", content=question))
            db_session.add(Message(session_id="travel", role="assistant", content="资料" * 50))
        await db_session.commit()

    async def loader(tokens, budget):
        return await load_history(SessionLocal, "travel", tokens, budget)

    await add_turns("上海出发，预算 5000", 30)
    await main.run_main_agent("复述预算", history_loader=loader)
    assert batches[0]["turns"][0][0]["content"] == "上海出发，预算 5000"
    assert "5000" in received[0][1]["content"]
    assert received[0][-1]["content"] == "复述预算"
    await main.run_main_agent("再次复述", history_loader=loader)
    assert len(batches) == 1
    await add_turns("改为 8000", 10)
    await main.run_main_agent("新预算", history_loader=loader)
    assert len(batches) == 2
    assert batches[1]["previous"]["constraints"] == ["上海出发", "5000"]
    assert any(turn[0]["content"] == "改为 8000" for turn in batches[1]["turns"])
    assert all("预算 5000" not in turn[0]["content"] for turn in batches[1]["turns"])
    assert "8000" in received[-1][1]["content"] and "5000" not in received[-1][1]["content"]
    assert (await db_session.get(SessionMemory, "travel")).version == 2
    await svc.ensure_session("other")
    assert await load_history(SessionLocal, "other", 900, AgentBudget()) == []
    await svc.delete_session("travel")
    async with SessionLocal() as db:
        assert await db.get(SessionMemory, "travel") is None


async def test_failed_summary_keeps_recent_turn_and_retries(db_session, monkeypatch):
    svc = SessionService(db_session)
    await svc.ensure_session("retry")
    for question in ("first", "last"):
        await svc.append("retry", "user", question)
        await svc.append("retry", "assistant", "文" * 350)
    replies = iter(["invalid", '{"goal":"test","constraints":[],"decisions":[],"open_questions":[],"summary":"first"}'])

    async def model(*args, **kwargs):
        return next(replies), [], {}

    monkeypatch.setattr(graph, "_call_model", model)
    budget = AgentBudget()
    budget.model_calls_left = 1
    assert (await load_history(SessionLocal, "retry", 600, budget))[0]["content"] == "last"
    assert budget.model_calls_left == 1
    recent = await load_history(SessionLocal, "retry", 600, AgentBudget())
    assert recent[0]["content"] == "last"
    assert await db_session.get(SessionMemory, "retry") is None
    restored = await load_history(SessionLocal, "retry", 600, AgentBudget())
    assert "first" in restored[0]["content"] and restored[1:] == recent

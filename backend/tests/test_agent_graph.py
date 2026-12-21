import asyncio
import json
from types import SimpleNamespace

import pytest

from app.core.agent_budget import ModelCallTimeout, current_budget
from app.modules.agent import graph
from app.modules.agent.main import run_main_agent
from app.modules.agent.trace import trace_sink


def tool_response(name, arguments):
    call = {
        "id": name + "-call",
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }
    tool_call = SimpleNamespace(id=call["id"], function=SimpleNamespace(**call["function"]))
    return "", [tool_call], {"role": "assistant", "content": "", "tool_calls": [call]}


async def test_main_and_search_graph_keep_separate_messages(monkeypatch):
    from app.modules.agent.subagents import search

    monkeypatch.setattr(graph.settings, "agent_max_model_calls", 4)
    monkeypatch.setattr(graph.settings, "agent_max_tool_calls", 2)
    monkeypatch.setattr(graph.settings, "agent_model_concurrency", 1)
    monkeypatch.setattr(graph.settings, "agent_tool_concurrency", 1)
    calls, saved, progress, tokens, trace = [], [], [], [], []

    async def fake_search(**kwargs):
        return {"results": [{"content": "evidence", "url": "https://example.org/article"}]}

    async def call_model(messages, tools, on_token, agent_name, **kwargs):
        calls.append(agent_name)
        if agent_name == "search_agent":
            assert messages[1] == {"role": "user", "content": "child question"}
            payload = json.loads(messages[-1]["content"])
            if payload["stage"] == "plan":
                answer = json.dumps({"query": "child question"})
            else:
                answer = json.dumps({"summary": payload["sources"][0]["content"],
                                     "sufficient": True, "source_ids": [1]})
        else:
            assert messages[1]["content"] == "parent history"
            if messages[-1]["role"] == "user":
                return tool_response("search_agent", {"query": "child question"})
            assert tools is None
            result = json.loads(messages[-1]["content"])
            assert result["status"] == "complete"
            assert result["sources"][0]["url"] == "https://example.org/article"
            answer = result["summary"]
            await on_token(answer)
        return answer, [], {"role": "assistant", "content": answer}

    async def save(message):
        saved.append(message)

    async def report(event):
        progress.append(event)

    async def token(delta):
        tokens.append(delta)

    async def record(event):
        trace.append(event)

    monkeypatch.setattr(search, "tavily_search", fake_search)
    monkeypatch.setattr(graph, "_call_model", call_model)
    trace_token = trace_sink.set(record)
    try:
        answer = await asyncio.wait_for(run_main_agent(
            "parent question", history=[{"role": "assistant", "content": "parent history"}],
            on_message=save, on_progress=report, on_token=token,
        ), timeout=2)
    finally:
        trace_sink.reset(trace_token)

    assert answer == "evidence"
    assert tokens == ["evidence"]
    assert calls == ["main_agent", "search_agent", "search_agent", "main_agent"]
    assert [message["role"] for message in saved] == ["assistant", "tool", "assistant"]
    assert [(event["agent"], event["type"]) for event in progress] == [
        ("main_agent", "progress"), ("search_agent", "progress"),
        ("search_agent", "tool_result"), ("main_agent", "tool_result"),
    ]
    assert "args" not in progress[1]
    assert [(event["step"], event["status"]) for event in trace] == [
        ("search_agent", "running"), ("plan", "running"), ("plan", "done"),
        ("search", "running"), ("search", "done"), ("assess", "running"),
        ("assess", "done"), ("search_agent", "done"),
    ]
    assert all(event["parent_step_id"] == trace[0]["step_id"] for event in trace[1:-1])


async def test_graph_finalizes_without_tools_at_round_limit(monkeypatch):
    model_tools, events = [], []
    schema = [{"type": "function", "function": {"name": "lookup"}}]
    citation = {"chunk_id": 1, "title": "doc", "score": 1.0}

    async def lookup():
        return {"citations": [citation]}

    async def report(event):
        events.append(event)

    async def call_model(messages, tools, on_token, agent_name, **kwargs):
        model_tools.append(tools)
        if tools:
            return tool_response("lookup", {})
        assert agent_name == "test"
        assert sum(message["role"] == "tool" for message in messages) == graph.MAX_ROUNDS
        return "finished", [], {"role": "assistant", "content": "finished"}

    monkeypatch.setattr(graph, "_call_model", call_model)
    answer = await graph.run_agent_graph(
        "test prompt", schema, {"lookup": lookup}, "question",
        on_progress=report, agent_name="test",
    )

    assert answer == "finished"
    assert model_tools == [schema] * graph.MAX_ROUNDS + [None]
    assert [event["round"] for event in events if event["type"] == "progress"] == list(
        range(1, graph.MAX_ROUNDS + 1)
    )
    assert [event["items"] for event in events if event["type"] == "citations"] == (
        [[citation]] * graph.MAX_ROUNDS
    )


async def test_tool_timeout_and_shared_tool_limit(monkeypatch):
    monkeypatch.setattr(graph.settings, "agent_max_tool_calls", 2)
    monkeypatch.setattr(graph.settings, "agent_tool_concurrency", 1)
    monkeypatch.setattr(graph.settings, "agent_tool_timeout", 0.05)
    started, stopped = [], []
    schema = [{"type": "function", "function": {"name": "lookup"}}]

    async def lookup(index):
        started.append(index)
        if index == 1:
            try:
                await asyncio.Event().wait()
            finally:
                stopped.append(index)
        return {"index": index}

    async def call_model(messages, tools, *args, **kwargs):
        if tools:
            calls, declarations = [], []
            for index in (1, 2, 3):
                _, [call], msg = tool_response("lookup", {"index": index})
                call.id = str(index)
                msg["tool_calls"][0]["id"] = call.id
                calls.append(call)
                declarations.extend(msg["tool_calls"])
            return "", calls, {"role": "assistant", "content": "", "tool_calls": declarations}
        results = [json.loads(msg["content"]) for msg in messages if msg["role"] == "tool"]
        assert results == [
            {"error": "工具 lookup 执行超时"},
            {"index": 2},
            {"error": "工具调用预算已用完"},
        ]
        return "finished", [], {"role": "assistant", "content": "finished"}

    monkeypatch.setattr(graph, "_call_model", call_model)
    assert await graph.run_agent_graph("prompt", schema, {"lookup": lookup}, "question") == "finished"
    assert started == [1, 2]
    assert stopped == [1]


async def test_parallel_trace_finishes_before_sibling_without_reordering_tool_messages(monkeypatch):
    schema = [{"type": "function", "function": {"name": "lookup"}}]
    monkeypatch.setattr(graph.settings, "agent_tool_concurrency", 2)
    monkeypatch.setattr(graph.settings, "agent_max_tool_calls", 4)
    monkeypatch.setattr(graph.settings, "agent_max_model_calls", 4)
    slow_started = asyncio.Event()
    fast_reported = asyncio.Event()
    trace = []

    async def lookup(index):
        if index == 1:
            slow_started.set()
            await fast_reported.wait()
        else:
            await slow_started.wait()
        return {"index": index}

    async def report(event):
        trace.append(event)
        if event["status"] == "done":
            fast_reported.set()

    async def call_model(messages, tools, *args, **kwargs):
        if messages[-1]["role"] == "user":
            calls = [tool_response("lookup", {"index": index}) for index in (1, 2)]
            for index, (_, [call], msg) in enumerate(calls):
                call.id = str(index)
                msg["tool_calls"][0]["id"] = call.id
            return "", [call[1][0] for call in calls], {
                "role": "assistant", "content": "",
                "tool_calls": [call[2]["tool_calls"][0] for call in calls],
            }
        assert [json.loads(m["content"])["index"] for m in messages if m["role"] == "tool"] == [1, 2]
        return "finished", [], {"role": "assistant", "content": "finished"}

    monkeypatch.setattr(graph, "_call_model", call_model)
    token = trace_sink.set(report)
    try:
        assert await asyncio.wait_for(
            graph.run_agent_graph("prompt", schema, {"lookup": lookup}, "question"),
            timeout=2,
        ) == "finished"
    finally:
        trace_sink.reset(token)
    assert [event["status"] for event in trace] == ["running", "running", "done", "done"]
    assert trace[0]["step_id"] != trace[1]["step_id"]
    assert trace[2]["step_id"] == trace[1]["step_id"]
    assert trace[3]["step_id"] == trace[0]["step_id"]


async def test_child_model_timeout_returns_tool_error_to_parent(monkeypatch):
    trace = []

    async def record(event):
        trace.append(event)

    async def model(messages, tools, on_token, agent_name, **kwargs):
        if agent_name == "weather_agent":
            await asyncio.Event().wait()
        if messages[-1]["role"] == "user":
            return tool_response("weather_agent", {"query": "杭州天气"})
        assert messages[-1]["role"] == "tool"
        assert json.loads(messages[-1]["content"]) == {"error": "模型响应超时：长时间未收到数据"}
        return "天气暂不可用", [], {"role": "assistant", "content": "天气暂不可用"}

    monkeypatch.setattr(graph.settings, "agent_model_timeout", 0.05)
    monkeypatch.setattr(graph, "_call_model", model)
    token = trace_sink.set(record)
    try:
        assert await asyncio.wait_for(run_main_agent("杭州天气"), timeout=2) == "天气暂不可用"
    finally:
        trace_sink.reset(token)
    assert trace[-1]["step"] == "weather_agent"
    assert trace[-1]["status"] == "timeout"


async def test_model_timeout_cancels_call_and_resets_budget(monkeypatch):
    cancelled = asyncio.Event()

    async def slow_model(*args, **kwargs):
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    monkeypatch.setattr(graph.settings, "agent_model_timeout", 0.05)
    monkeypatch.setattr(graph, "_call_model", slow_model)

    with pytest.raises(ModelCallTimeout, match="模型响应超时"):
        await graph.run_agent_graph("prompt", [], {}, "question")

    assert cancelled.is_set()
    assert current_budget.get() is None


@pytest.mark.parametrize("stall", [False, True])
async def test_stream_timeout_tracks_time_since_last_chunk(monkeypatch, stall):
    tokens = []
    closed = asyncio.Event()

    class Stream:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            closed.set()

        async def __aiter__(self):
            for part in ("first", "second", "third"):
                await asyncio.sleep(0.06)
                delta = SimpleNamespace(content=part, tool_calls=[])
                yield SimpleNamespace(choices=[SimpleNamespace(delta=delta)])
            if stall:
                await asyncio.Event().wait()

    async def create(**kwargs):
        return Stream()

    async def on_token(delta):
        tokens.append(delta)

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(graph, "get_llm_client", lambda: SimpleNamespace(with_options=lambda **kwargs: client))
    monkeypatch.setattr(graph.settings, "agent_model_timeout", 0.15)
    monkeypatch.setattr(graph.settings, "agent_task_timeout", 2)

    async def run():
        return await graph.run_agent_graph("prompt", [], {}, "question", on_token=on_token)

    if stall:
        with pytest.raises(ModelCallTimeout, match="长时间未收到数据"):
            await run()
    else:
        assert await run() == "firstsecondthird"

    assert tokens == ["first", "second", "third"]
    assert closed.is_set()

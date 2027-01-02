import json

import pytest

from app.core.agent_budget import AgentBudget, current_budget
from app.modules.agent import graph
from app.modules.agent.subagents import search
from app.modules.agent.utils.trace import trace_sink


def simulate(monkeypatch, replies, batches):
    calls = []
    replies = iter(replies)
    batches = iter(batches)

    async def model(*args, **kwargs):
        reply = next(replies)
        return json.dumps(reply), [], {}

    async def web(**kwargs):
        calls.append(kwargs)
        return next(batches)

    monkeypatch.setattr(graph, "_call_model", model)
    monkeypatch.setattr(search, "tavily_search", web)
    return calls


first = {"url": "https://example.org/a", "content": "First", "published_date": "2026-01-01"}
plan = {"query": "alpha", "topic": "news", "days": 2}
partial = {"sufficient": False, "source_ids": [1], "summary": "First",
           "gap": "missing date", "follow_up": "alpha release"}


async def test_supplement_merges_evidence_and_preserves_news_window(monkeypatch):
    second = {"url": "https://example.org/b", "content": "Second"}
    calls = simulate(monkeypatch, [plan, partial, {
        "sufficient": True, "source_ids": [1, 2], "summary": "Both",
    }], [{"results": [first]}, {"results": [dict(first, url=first["url"]+"#part"), second]}])
    result = await search.run_search_agent("alpha")
    assert calls == [plan, dict(plan, query="alpha release")]
    assert result["status"] == "complete"
    assert [item["url"] for item in result["sources"]] == [first["url"], second["url"]]
    assert result["sources"][0]["published_date"] == first["published_date"]


async def test_failed_supplement_keeps_first_evidence(monkeypatch):
    calls = simulate(monkeypatch, [plan, partial],
                     [{"results": [first]}, {"error": "offline"}])
    result = await search.run_search_agent("alpha")
    assert len(calls) == 2
    assert result["status"] == "partial"
    assert result["summary"] == "First"
    assert "missing date" in result["limitations"]


@pytest.mark.parametrize("available", [True, False])
async def test_reads_selected_webpage_or_falls_back_to_supplement(monkeypatch, available):
    second = {"url": "https://example.org/b", "content": "Second"}
    calls = simulate(monkeypatch, [
        plan, dict(partial, fetch_source_id=1),
        {"sufficient": True, "source_ids": [1 if available else 2], "summary": "Verified"},
    ], [{"results": [first]}, {"results": [second]}])
    traced = []
    fetched = []

    async def read(url):
        fetched.append(url)
        return {"content": "More evidence"} if available else {"error": "unavailable"}

    async def record(event):
        assert not {"args", "detail", "output", "error"}.intersection(event)
        assert "alpha" not in str(event)
        if "step" in event:
            traced.append((event["step"], event["status"]))

    monkeypatch.setattr(search, "fetch_url", read)
    token = trace_sink.set(record)
    try:
        result = await search.run_search_agent("alpha", on_progress=record)
    finally:
        trace_sink.reset(token)
    assert fetched == [first["url"]]
    assert result["status"] == "complete"
    assert ("fetch_url", "running") in traced
    assert ("fetch_url", "done" if available else "error") in traced
    if available:
        assert calls == [plan]
        assert "More evidence" in result["sources"][0]["content"]
    else:
        assert len(calls) == 2
        assert result["sources"][0]["url"] == second["url"]


@pytest.mark.parametrize("batch,status", [({"results": []}, "empty"), ({"error": "offline"}, "error")])
async def test_no_duplicate_query_or_unverified_summary(monkeypatch, batch, status):
    calls = simulate(monkeypatch, [plan, dict(partial, follow_up=" ALPHA ")], [batch])
    result = await search.run_search_agent("alpha")
    assert len(calls) == 1
    assert result["status"] == status
    assert not result["summary"] and not result["sources"]


async def test_reserves_parent_final_call(monkeypatch):
    budget = AgentBudget()
    budget.model_calls_left = 1
    budget.tool_calls_left = 1
    calls = simulate(monkeypatch, [], [{"results": [first]}])
    token = current_budget.set(budget)
    try:
        result = await search.run_search_agent("alpha")
    finally:
        current_budget.reset(token)
    assert result["status"] == "partial"
    assert len(calls) == 1
    assert budget.model_calls_left == 1 and budget.tool_calls_left == 0


async def test_exhausted_budget_stops_before_supplement(monkeypatch):
    budget = AgentBudget()
    budget.tool_calls_left = 1
    calls = simulate(monkeypatch, [plan, partial], [{"results": [first]}])
    token = current_budget.set(budget)
    try:
        result = await search.run_search_agent("alpha")
    finally:
        current_budget.reset(token)
    assert len(calls) == 1
    assert result["status"] == "partial"
    assert "工具预算不足" in result["limitations"]

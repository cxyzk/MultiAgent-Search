from unittest.mock import AsyncMock
from types import SimpleNamespace

import httpx
from openai import APIConnectionError, APITimeoutError
import pytest
from sqlalchemy import select
from app.core import usage
from app.core.context import current_task
from app.db.models import LlmCall


async def test_retry_connection_then_success(db_session, monkeypatch):
    sleep = AsyncMock()
    monkeypatch.setattr(usage, "asyncio", SimpleNamespace(sleep=sleep, CancelledError=usage.asyncio.CancelledError))
    attempts = []

    async def send(state):
        attempts.append(state)
        if len(attempts) < 3:
            raise httpx.ConnectError("offline")
        state["usage"] = SimpleNamespace(prompt_tokens=100, prompt_cache_hit_tokens=80)
        return "done"

    assert await usage.run_recorded("main_agent", send) == "done"
    rows = (await db_session.scalars(select(LlmCall).order_by(LlmCall.id))).all()
    assert [r.attempt for r in rows] == [1, 2, 3]
    assert [r.status for r in rows] == ["failed", "failed", "success"]
    assert len({r.call_id for r in rows}) == 1
    assert not rows[0].usage_known and rows[2].cache_hit_tokens == 80
    assert [c.args[0] for c in sleep.await_args_list] == [1, 2]


@pytest.mark.parametrize("error, cause", [
    (APIConnectionError, httpx.RemoteProtocolError),
    (APITimeoutError, httpx.ReadTimeout),
])
async def test_sdk_pre_response_retry(error, cause, monkeypatch):
    monkeypatch.setattr(usage, "asyncio", SimpleNamespace(sleep=AsyncMock(), CancelledError=usage.asyncio.CancelledError))
    attempts = []

    async def send(state):
        attempts.append(state)
        if len(attempts) == 1:
            raise error(request=httpx.Request("POST", "https://example.org")) from cause("interrupted")
        return "recovered"

    assert await usage.run_recorded("main_agent", send) == "recovered"
    assert len(attempts) == 2


async def test_no_retry_after_stream_start(db_session):
    async def interrupted(state):
        state["started"] = True
        raise httpx.ConnectError("stream interrupted")

    with pytest.raises(httpx.ConnectError):
        await usage.run_recorded("main_agent", interrupted)
    row = (await db_session.scalars(select(LlmCall))).one()
    assert row.error_type == "ConnectError" and row.status == "failed"


async def test_task_totals_keep_attempt_and_reasoning_semantics():
    token = current_task.set({"task_id": "totals"})
    try:
        data = SimpleNamespace(prompt_tokens=12, completion_tokens=3, prompt_cache_hit_tokens=4,
                               completion_tokens_details=SimpleNamespace(reasoning_tokens=1))
        await usage.record_llm_call(agent_name="main", usage=data, latency_ms=10)
        await usage.record_llm_call(agent_name="main", usage=data, latency_ms=7, status="failed")
    finally:
        current_task.reset(token)
    assert await usage.summarize_task_usage("totals") == {
        "calls": 1, "prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15,
        "cache_hit_tokens": 4, "llm_latency_ms": 10, "reasoning_latency_ms": 17,
    }
    assert (await usage.summarize_task_usage("empty"))["calls"] == 0

import asyncio
import json
from types import SimpleNamespace
from uuid import uuid4

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from openai.types.chat import ChatCompletionMessage

from app.modules.agent import graph
from app.modules.chat.services import runner as service
from app.modules.chat.services.sse import sse_service
from app.modules.chat.services.task_manager import _active


async def test_reconnect_restores_partial_output_then_only_new_deltas(client, monkeypatch):
    ready, resume = asyncio.Event(), asyncio.Event()
    citation = {"chunk_id": 1, "title": "文档", "score": 0.9}
    calls = []

    async def agent(query, on_reasoning, on_token, on_progress, on_message, **kwargs):
        calls.append(query)
        await on_reasoning("分析")
        await on_progress({"type": "citations", "items": [citation, citation], "tool": "kb_search"})
        await on_token("第一段")
        ready.set()
        await asyncio.wait_for(resume.wait(), 5)
        await on_token("第二段")
        await on_message({"role": "assistant", "content": "第一段第二段"})
        return "第一段第二段"

    monkeypatch.setattr(service, "run_main_agent", agent)
    response = await client.post("/api/task", json={"query": "question", "deep_think": True})
    sid, tid = response.json()["session_id"], response.json()["task_id"]
    job = _active[sid].job
    first = sse_service.generate(sid, tid)
    other_sid = str(uuid4())
    other = sse_service.generate(other_sid)
    tab = sse_service.generate(sid)
    reconnected = sse_service.generate(sid, tid)

    async def read(stream):
        return json.loads((await asyncio.wait_for(anext(stream), 2))[6:])

    try:
        await asyncio.wait_for(ready.wait(), 2)
        await anext(first)
        assert (await read(first))["type"] == "started"
        await first.aclose()
        await anext(other)
        await sse_service.push(other_sid, {"type": "token", "delta": "unrelated"})
        assert await read(other) == {"type": "token", "delta": "unrelated"}
        await anext(tab)
        await anext(reconnected)
        # New tokens arriving between headers and snapshot must not appear twice.
        resume.set()
        await asyncio.wait_for(job, 3)
        assert "event: sync" in await anext(reconnected)
        for stream in (tab, reconnected):
            assert await read(stream) == {
                "type": "checkpoint", "task_id": tid, "content": "第一段",
                "reasoning": "分析", "citations": [citation],
            }
            assert (await read(stream))["delta"] == "第二段"
            assert (await read(stream))["content"] == "第一段第二段"
        assert calls == ["question"]
        assert sid not in sse_service.checkpoints
        task = (await client.get(f"/api/session/{sid}/tasks")).json()[0]
        assert task["deep_think"]
        assert task["interrupt_reason"] is None
        assert other_sid not in sse_service.checkpoints
    finally:
        resume.set()
        for stream in (first, other, tab, reconnected):
            await stream.aclose()
        await job


async def test_streamed_and_nonstreamed_calls_share_serializable_format(monkeypatch):
    call = {"type": "function", "id": "id-1", "function": {"name": "lookup", "arguments": '{"n":1}'}}
    message = ChatCompletionMessage(role="assistant", content="", tool_calls=[call])

    class Stream:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def __aiter__(self):
            for index, part in enumerate(['{"n":', '1}']):
                fn = SimpleNamespace(name="lookup" if index == 0 else None, arguments=part)
                fragment = SimpleNamespace(index=0, id="id-1" if index == 0 else None, function=fn)
                delta = SimpleNamespace(content=None, tool_calls=[fragment])
                yield SimpleNamespace(choices=[SimpleNamespace(delta=delta)])

    async def create(**kwargs):
        if kwargs.get("stream"):
            return Stream()
        return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=None)

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(graph, "get_llm_client", lambda: SimpleNamespace(with_options=lambda **kw: client))
    async def on_text(delta):
        raise AssertionError("unexpected text during tool call")

    serde = JsonPlusSerializer()
    for on_token in (None, on_text):
        _, calls, saved = await graph._request_model({}, [], [], on_token)
        assert calls == saved["tool_calls"] == [call]
        assert serde.loads_typed(serde.dumps_typed(saved)) == saved

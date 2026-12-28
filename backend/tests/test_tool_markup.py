from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from openai.types.chat import ChatCompletionMessage

from app.modules.agent import graph, main
from app.modules.agent.utils.tool_markup import TextStream, ToolMarkupError, clean_tool_text
from app.modules.chat.services.session import SessionService


LEAK = (
    '<｜｜DSML｜｜ calls> <｜｜DSML｜｜ invoke name="tavily_search"> '
    '<｜｜DSML｜｜ parameter name="query" string="true">408 第41题 二叉树原题'
    r'\</｜｜DSML｜｜ parameter> \</｜｜DSML｜｜ invoke> \</｜｜DSML｜｜ calls>'
)


@pytest.mark.parametrize("block", [LEAK, LEAK.replace("｜｜", "|"), LEAK.replace("｜", "|"), LEAK[:100]])
async def test_stream_blocks_split_markup_without_breaking_code(block):
    prefix = "a < b && x > 0\n<div>示例</div>\n"
    raw = prefix + block + "结论"
    expected = prefix + ("结论" if block.endswith("calls>") else "")
    assert clean_tool_text(raw) == expected
    for i in range(len(raw) + 1):
        sent = []

        async def send(delta):
            sent.append(delta)

        stream = TextStream(send)
        await stream(raw[:i])
        await stream(raw[i:])
        await stream.finish()
        assert "".join(sent) == expected


async def test_search_then_malformed_text_retries_only_answer(monkeypatch):
    requests, sent, thoughts, saved = [], [], [], []
    search = AsyncMock(return_value={"results": [{"content": "已有证据"}]})
    monkeypatch.setattr(main, "tavily_search", search)
    monkeypatch.setattr(graph.settings, "agent_max_model_calls", 3)
    monkeypatch.setattr(graph.settings, "agent_model_concurrency", 1)

    class Stream:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def __aiter__(self):
            if len(requests) == 1:
                fn = SimpleNamespace(name="tavily_search", arguments='{"query":"408"}')
                call = SimpleNamespace(index=0, id="native", function=fn)
                yield chunk(reasoning="查证", calls=[call])
            elif len(requests) == 2:
                for c in LEAK:
                    yield chunk(content=c, reasoning=c)
            else:
                yield chunk(content="根据已有证据回答")

    def chunk(content=None, reasoning=None, calls=None):
        delta = SimpleNamespace(content=content, reasoning_content=reasoning, tool_calls=calls)
        return SimpleNamespace(choices=[SimpleNamespace(delta=delta)])

    async def create(**kwargs):
        requests.append(kwargs)
        return Stream()

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(graph, "get_llm_client", lambda: SimpleNamespace(with_options=lambda **kw: client))

    async def emit(delta):
        sent.append(delta)

    async def reason(delta):
        thoughts.append(delta)

    async def save(msg):
        saved.append(msg)

    answer = await main.run_main_agent("查一下408", on_token=emit, on_reasoning=reason,
                                       deep_think=True, on_message=save)
    assert answer == "".join(sent) == saved[-1]["content"] == "根据已有证据回答"
    assert "".join(thoughts) == "查证"
    assert [m["role"] for m in saved] == ["assistant", "tool", "assistant"]
    assert requests[1]["messages"][-2]["reasoning_content"] == "查证"
    assert len(requests) == 3 and "tools" not in requests[-1]
    assert "已有证据" in requests[-1]["messages"][-1]["content"]
    assert "DSML" not in str(requests[-1]["messages"])
    search.assert_awaited_once_with(query="408")


async def test_first_call_can_recover_with_real_tool_arguments(monkeypatch):
    search = AsyncMock(return_value={"results": [{"content": "证据"}]})
    monkeypatch.setattr(main, "tavily_search", search)
    call = {"id": "real", "type": "function",
            "function": {"name": "tavily_search", "arguments": '{"query":"原始查询"}'}}
    model = AsyncMock(side_effect=[
        (LEAK, [], {"role": "assistant", "content": LEAK}),
        ("", [call], {"role": "assistant", "content": "", "tool_calls": [call]}),
        ("检索结果", [], {"role": "assistant", "content": "检索结果"}),
    ])
    monkeypatch.setattr(graph, "_call_model", model)
    assert await main.run_main_agent("原始查询") == "检索结果"
    assert model.await_count == 3
    assert "DSML" not in str(model.await_args_list[1].args[0])
    search.assert_awaited_once_with(query="原始查询")


@pytest.mark.parametrize("budget", [1, 2, 5])
async def test_invalid_text_never_executes_and_retry_is_bounded(monkeypatch, budget):
    monkeypatch.setattr(graph.settings, "agent_max_model_calls", budget)
    search = AsyncMock()
    monkeypatch.setattr(main, "tavily_search", search)
    message = ChatCompletionMessage(role="assistant", content=LEAK)
    model = AsyncMock(return_value=SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=None))
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=model)))
    monkeypatch.setattr(graph, "get_llm_client", lambda: SimpleNamespace(with_options=lambda **kw: client))
    save = AsyncMock()
    with pytest.raises(ToolMarkupError):
        await main.run_main_agent("查一下408", on_message=save)
    assert model.await_count == min(budget, 2)
    if budget > 1:
        assert any(t["function"]["name"] == "tavily_search"
                   for t in model.await_args_list[0].kwargs["tools"])
    search.assert_not_awaited()
    save.assert_not_awaited()


async def test_legacy_markup_is_not_replayed_or_shown(db_session):
    sessions = SessionService(db_session)
    await sessions.ensure_session("leak")
    await sessions.append("leak", "user", "查询")
    await sessions.append("leak", "assistant", LEAK)
    await sessions.append("leak", "user", LEAK)
    await sessions.append("leak", "assistant", LEAK + "回答")
    visible = (await sessions.list_messages("leak"))["items"]
    assert visible[1]["content"] and "DSML" not in visible[1]["content"]
    assert visible[2]["content"] == LEAK
    assert visible[3]["content"] == "回答"
    assert await sessions.get_history("leak") == [
        {"role": "user", "content": LEAK}, {"role": "assistant", "content": "回答"},
    ]

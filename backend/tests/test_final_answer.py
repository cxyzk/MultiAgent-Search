import json
from unittest.mock import AsyncMock

import pytest

from app.modules.agent import graph, main
from app.modules.agent.final_answer import final_request
from app.modules.memory.utils.context import estimate_tokens
from app.modules.memory.utils.evidence import reference_urls


def add_result(messages, name, data):
    call = {"id": str(len(messages)), "function": {"name": name, "arguments": "私有调用参数"}}
    messages.extend([
        {"role": "assistant", "tool_calls": [call], "reasoning_content": "工具推理", "content": ""},
        {"role": "tool", "tool_call_id": call["id"], "content": json.dumps(data, ensure_ascii=False)},
    ])


def test_final_request_keeps_context_and_prioritizes_unique_sources():
    messages = [
        {"role": "system", "content": "原调度说明"},
        {"role": "assistant", "content": "账号记忆"},
        {"role": "user", "content": "今年 408 第 41 题的原题是什么？"},
        {"role": "assistant", "content": "你说的是哪一年的考试？"},
        {"role": "user", "content": "你自己搜索吧"},
    ]
    url = "https://example.org/exam"
    add_result(messages, "tavily_search", {"results": [
        {"url": url + "#a", "content": "重复摘要"},
        {"url": "javascript:void(0)", "content": "无效来源"},
        *[{"url": f"https://example.org/{i}", "content": "检索片段" * 400} for i in range(33)],
    ]})
    add_result(messages, "search_agent", {"status": "partial", "limitations": ["年份待核实"],
                "sources": [{"title": "题解", "url": "https://example.org/1", "content": "筛选后的证据"}]})
    add_result(messages, "fetch_url", {"url": url, "title": "试卷", "content": "网页原文" * 2100})
    add_result(messages, "kb_search", {"results": [{"chunk_id": 5, "title": "内部讲义", "content": "资料"}]})
    request, links = final_request(messages)
    assert [m["role"] for m in request] == ["system", "user"]
    payload = json.loads(request[1]["content"])
    assert payload["question"] == "你自己搜索吧"
    assert "408" in payload["recent"][0]["question"]
    assert "哪一年" in payload["recent"][0]["answer"]
    for text in ["原调度说明", "账号记忆", "工具推理", "私有调用参数", "重复摘要", "无效来源"]:
        assert text not in str(request)
    for text in ["年份待核实", "筛选后的证据", "网页原文", "内部讲义"]:
        assert text in str(payload["evidence"])
    assert links[0] == url and len(links) == len(set(links))
    assert estimate_tokens(request[1]["content"]) < 6500
    assert "重复摘要" in messages[6]["content"]


@pytest.mark.parametrize("trigger", ["rounds", "context", "models", "tools"])
async def test_bad_final_answer_preserves_sources_without_more_search(monkeypatch, trigger):
    monkeypatch.setattr(graph.settings, "agent_max_model_calls", 2 if trigger == "models" else 4)
    if trigger == "rounds":
        monkeypatch.setattr(graph, "MAX_ROUNDS", 1)
    if trigger == "tools":
        monkeypatch.setattr(graph.settings, "agent_max_tool_calls", 1)
    url = "https://example.org/source"
    text = "资料" * (20000 if trigger == "context" else 10)
    search = AsyncMock(return_value={"results": [{"title": "资料", "url": url, "content": text}]})
    monkeypatch.setattr(main, "tavily_search", search)
    requests, saved, tokens = [], [], []
    call = {"id": "s", "function": {"name": "tavily_search", "arguments": '{"query":"408"}'}}

    async def model(messages, tools, on_token, **kwargs):
        requests.append(messages)
        if len(requests) == 1:
            return "", [call], {"role": "assistant", "tool_calls": [call], "content": ""}
        assert not tools
        assert [m["role"] for m in messages] == ["system", "user"]
        assert url in messages[1]["content"]
        if len(requests) == 2:
            leak = "<｜｜DSML｜｜ calls>输出异常"
            await on_token(leak)
            return leak, [], {"role": "assistant", "content": leak}
        # 即使服务商在禁用工具后返回结构化调用，也不能重新进入工具循环。
        return "", [call], {"role": "assistant", "tool_calls": [call], "content": ""}

    async def save(msg):
        saved.append(msg)

    async def emit(delta):
        tokens.append(delta)

    monkeypatch.setattr(graph, "_call_model", model)
    answer = await main.run_main_agent("搜索 408", on_message=save, on_token=emit)
    assert len(requests) == (2 if trigger == "models" else 3)
    search.assert_awaited_once_with(query="408")
    assert [m["role"] for m in saved] == ["assistant", "tool", "assistant"]
    assert answer == "".join(tokens) == saved[-1]["content"]
    assert reference_urls(answer) == [url]
    assert "尚未核实" in answer and "DSML" not in answer

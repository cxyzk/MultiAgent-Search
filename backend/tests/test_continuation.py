from app.modules.agent import main


async def test_continue_keeps_web_tools_and_stays_focused_on_current_chat(monkeypatch):
    async def capture(**kwargs):
        return kwargs

    async def load(tokens, budget):
        return []

    monkeypatch.setattr(main, "run_agent_graph", capture)
    history = [{"role": "user", "content": "讲一下递归"}, {"role": "assistant", "content": "先说基本情况"}]
    web_tools = {"tavily_search", "search_agent", "fetch_url"}
    for phrase in ("继续", "请继续讲吧！", "接着说"):
        result = await main.run_main_agent(phrase, history=history)
        assert result["history"] == history
        assert result["tool_map"].keys() == web_tools
        assert "优先接着当前会话最近一轮的内容继续" in result["system_prompt"]
        assert "上次会话摘要" in result["system_prompt"]
    empty = await main.run_main_agent("继续", history_loader=load)
    assert empty["tool_map"].keys() == web_tools
    explicit = await main.run_main_agent("继续上次调研", history_loader=load)
    assert {"recall_research", "tavily_search"} <= explicit["tool_map"].keys()

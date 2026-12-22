from app.modules.agent import main


async def test_continue_stays_local_unless_research_is_requested(monkeypatch):
    async def capture(**kwargs):
        return kwargs

    async def load(tokens, budget):
        return []

    monkeypatch.setattr(main, "run_agent_graph", capture)
    history = [{"role": "user", "content": "讲一下递归"}, {"role": "assistant", "content": "先说基本情况"}]
    for phrase in ("继续", "请继续讲吧！", "接着说"):
        result = await main.run_main_agent(phrase, history=history)
        assert result["history"] == history
        assert not result["tools"] and not result["tool_map"]
    empty = await main.run_main_agent("继续", history_loader=load)
    assert not empty["tool_map"]
    explicit = await main.run_main_agent("继续上次调研", history_loader=load)
    assert {"recall_research", "tavily_search"} <= explicit["tool_map"].keys()

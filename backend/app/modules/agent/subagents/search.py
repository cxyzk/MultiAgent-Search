'''
搜索子智能体通过独立的提示词和工具配置运行共享执行图。
'''

from datetime import datetime

from ..graph import run_agent_graph
from ..prompts import SEARCH_AGENT_PROMPT_TEMPLATE, render
from ..tools.tavily_search import tavily_search, TAVILY_TOOL_SCHEMA

async def run_search_agent(query: str, on_progress=None) -> str:
    now = datetime.now()
    today = f"{now:%Y-%m-%d} " + "周" + "一二三四五六日"[now.weekday()]
    return await run_agent_graph(
        system_prompt=render(SEARCH_AGENT_PROMPT_TEMPLATE, today=today),
        tools=[TAVILY_TOOL_SCHEMA],
        tool_map={"tavily_search": tavily_search},
        query=query,
        on_progress=on_progress,
        agent_name="search_agent",
    )

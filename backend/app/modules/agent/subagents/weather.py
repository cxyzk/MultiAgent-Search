"""天气子智能体：复用共享执行图，把用户问题转成 get_weather 调用。"""
from datetime import datetime

from ..graph import run_agent_graph
from ..prompts import WEATHER_AGENT_PROMPT_TEMPLATE, render
from ..tools.weather import get_weather, WEATHER_TOOL_SCHEMA


async def run_weather_agent(query: str, on_progress=None) -> str:
    now = datetime.now()
    today = f"{now:%Y-%m-%d} " + "周" + "一二三四五六日"[now.weekday()]
    return await run_agent_graph(
        system_prompt=render(WEATHER_AGENT_PROMPT_TEMPLATE, today=today),
        tools=[WEATHER_TOOL_SCHEMA],
        tool_map={"get_weather": get_weather},
        query=query,
        on_progress=on_progress,
        agent_name="weather_agent",
    )

from ..graph import run_agent_graph
from ..prompts import WEATHER_AGENT_PROMPT
from ..tools.weather import get_weather, WEATHER_TOOL_SCHEMA

async def run_weather_agent(query: str, on_progress=None) -> str:
    return await run_agent_graph(
        system_prompt=WEATHER_AGENT_PROMPT,
        tools=[WEATHER_TOOL_SCHEMA],
        tool_map={"get_weather": get_weather},
        query=query,
        on_progress=on_progress,
        agent_name="weather_agent",
    )

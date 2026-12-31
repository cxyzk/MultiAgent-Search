import re
from datetime import datetime
from zoneinfo import ZoneInfo

from app.core.config import settings
from app.core.tool_schema import tool_schema
from app.modules.memory.utils.context import HistoryLoader, fit_history, history_budget
from app.modules.memory.services.personal import memory_enabled
from app.modules.memory.tools.personal import MEMORY_SCHEMA, memory_tool
from app.modules.memory.tools.recall import RECALL_RESEARCH_SCHEMA, recall_research
from app.modules.memory.tools.recall import RECALL_EVIDENCE_SCHEMA, recall_evidence
from app.modules.skill import service as skill_service
from app.modules.skill.tools.load_skill import LOAD_SKILL_TOOL_SCHEMA, load_skill
from .graph import run_agent_graph
from .prompts import MAIN_AGENT_PROMPT_TEMPLATE, render
from .subagents.search import run_search_agent
from .subagents.weather import run_weather_agent
from .tools.fetch_url import FETCH_URL_TOOL_SCHEMA, fetch_url
from .tools.kb_search import KB_SEARCH_TOOL_SCHEMA, kb_search
from .tools.schemas import SearchAgentArgs, WeatherAgentArgs
from .tools.tavily_search import TAVILY_TOOL_SCHEMA, tavily_search

SEARCH_AGENT_SCHEMA = tool_schema(
    "search_agent",
    "复杂联网调研。适合需要交叉验证多个来源、核对冲突或多步检索的问题。简单查询优先用 tavily_search。",
    SearchAgentArgs,
)

WEATHER_AGENT_SCHEMA = tool_schema(
    "weather_agent",
    "天气查询子智能体。用户询问任意城市的当前实况、某天（昨天/明天/指定日期）或多日天气时调用，支持国内外城市。",
    WeatherAgentArgs,
)


async def run_main_agent(query: str, on_progress=None, history: list[dict] | None = None,
                         on_token=None, on_message=None, deep_think: bool = False,
                         on_reasoning=None, search_preference: str | None = None,
                         kb_titles: list[str] | None = None,
                         history_loader: HistoryLoader | None = None,
                         timezone: str | None = None) -> str:
    now = datetime.now(ZoneInfo(timezone) if timezone else None)
    today = f"{now:%Y-%m-%d} " + "周" + "一二三四五六日"[now.weekday()]

    # 知识库主题清单：让模型知道"哪些问题该先查库"，否则通用问题它会凭记忆直接答
    titles_text = "、".join(sorted(kb_titles)) if kb_titles else "（暂无文档）"

    tools = [KB_SEARCH_TOOL_SCHEMA, WEATHER_AGENT_SCHEMA]
    tool_map = {"kb_search": kb_search, "weather_agent": run_weather_agent}
    enabled = await memory_enabled() if history_loader else False
    if history_loader:
        tools.append(RECALL_EVIDENCE_SCHEMA)
        tool_map["recall_evidence"] = recall_evidence
    if enabled:
        tools.append(MEMORY_SCHEMA)
        tool_map["manage_memory"] = memory_tool(query)
        tools.append(RECALL_RESEARCH_SCHEMA)
        tool_map["recall_research"] = recall_research
    # Skills：只有 name + 用途进 prompt（几十 token），正文靠 load_skill 按需拉取
    skill_catalog = ""
    if settings.skill_enabled:
        skill_catalog = skill_service.catalog_text()
        if skill_catalog:
            tools.append(LOAD_SKILL_TOOL_SCHEMA)
            tool_map["load_skill"] = load_skill

    system_prompt = render(
        MAIN_AGENT_PROMPT_TEMPLATE,
        today=today,
        kb_titles=titles_text,
        skill_catalog=skill_catalog or "（暂无已安装技能）",
    )

    if re.fullmatch(r"(?:请)?(?:继续|接着)(?:说|讲|写|往下说|往下讲|往下写)?(?:吧|啊|呢)?[。！!，,~～…]*", query.strip()):
        tools = []
        tool_map = {}
        system_prompt += (
            "\n本轮是简短续聊。优先接着当前会话最近一轮的内容继续，通常不启动调研。"
            "优先完成上一条回答未讲完的部分或明确提出的下一步。"
            "当前会话还没有问答时，依据随后提供的上次会话摘要继续。"
            "当前会话和上次会话都不能确定方向时，再简短询问用户想继续哪部分。"
            "账号记忆不能单独作为续聊主题。"
            "若本轮没有实际调用工具，不要声称已经搜索或查过资料。"
        )
    tools.extend([TAVILY_TOOL_SCHEMA, SEARCH_AGENT_SCHEMA, FETCH_URL_TOOL_SCHEMA])
    tool_map.update(tavily_search=tavily_search, search_agent=run_search_agent, fetch_url=fetch_url)
    if search_preference == "prefer_search":
        system_prompt += (
            "\n\n本次请求偏好联网查证。公开来源能提高事实准确性或补充有效依据时，优先查证再回答。"
            "不必为纯写作、翻译或无事实查证需求的任务搜索。用户明确要求不联网时遵守。"
        )

    if history_loader and not enabled:
        system_prompt += "\n用户关闭了长期记忆。仅使用当前会话，禁止声称保存了记忆或查看了其他会话。"

    budget = history_budget(system_prompt, tools, query)
    return await run_agent_graph(
        system_prompt=system_prompt,
        tools=tools,
        tool_map=tool_map,
        query=query,
        on_progress=on_progress,
        agent_name="main_agent",
        history=fit_history(history, budget) if history else history,
        history_loader=history_loader,
        history_tokens=budget,
        on_token=on_token,
        on_message=on_message,
        deep_think=deep_think,
        on_reasoning=on_reasoning,
        delegating_tools=frozenset({"weather_agent", "search_agent"}),
    )

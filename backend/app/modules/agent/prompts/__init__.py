"""主智能体与子智能体的 system prompt。

正文是同目录的 .md；这里只负责读文件，改文案不用碰 Python。
"""
from pathlib import Path

from app.core.prompt import load, render

_DIR = Path(__file__).resolve().parent

MAIN_AGENT_PROMPT_TEMPLATE = load(_DIR, "main")
FINAL_ANSWER_PROMPT = load(_DIR, "final_answer")
SEARCH_AGENT_PROMPT_TEMPLATE = load(_DIR, "search")
WEATHER_AGENT_PROMPT_TEMPLATE = load(_DIR, "weather")

__all__ = [
    "MAIN_AGENT_PROMPT_TEMPLATE",
    "FINAL_ANSWER_PROMPT",
    "SEARCH_AGENT_PROMPT_TEMPLATE",
    "WEATHER_AGENT_PROMPT_TEMPLATE",
    "render",
]

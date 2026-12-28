"""主 Agent 历史窗口。预算仅影响模型输入，原始消息始终完整保存。"""

import json
from collections.abc import Awaitable, Callable

from app.core.agent_budget import AgentBudget

from app.core.config import settings

MESSAGE_OVERHEAD = 6
OMISSION = "\n[历史过长，中间已省略]\n"
HistoryLoader = Callable[[int, AgentBudget], Awaitable[list[dict]]]


def estimate_tokens(text: str) -> int:
    """本地近似值：每 3 个 UTF-8 字节约 1 token，兼顾中文和英文。"""
    return (len(text.encode("utf-8")) + 2) // 3


def history_budget(system_prompt: str, tools: list[dict], query: str) -> int:
    tool_schema = json.dumps(tools, ensure_ascii=False)
    fixed = sum(estimate_tokens(text) for text in (system_prompt, tool_schema, query))
    available = (
        settings.agent_context_tokens - fixed - 2 * MESSAGE_OVERHEAD
        - settings.agent_tool_reserve_tokens - settings.agent_answer_reserve_tokens
    )
    return max(0, min(settings.agent_history_tokens, available))


def _excerpt(text: str, tokens: int) -> str:
    if estimate_tokens(text) <= tokens:
        return text
    data = text.encode("utf-8")
    half = (tokens * 3 - len(OMISSION.encode("utf-8"))) // 2
    if half < 4:
        return ""
    return data[:half].decode("utf-8", "ignore") + OMISSION + data[-half:].decode("utf-8", "ignore")


class HistoryWindow:
    """从最新一轮往前填充，只有最新一轮自身超限时才取节选。"""

    def __init__(self, budget: int):
        self.remaining = budget
        self.turns: list[list[dict]] = []

    def add(self, turn: list[dict]) -> bool:
        cost = sum(MESSAGE_OVERHEAD + estimate_tokens(msg["content"]) for msg in turn)
        if cost <= self.remaining:
            self.turns.append(turn)
            self.remaining -= cost
            return True
        if not self.turns and len(turn) == 2:
            question, answer = turn
            space = self.remaining - 2 * MESSAGE_OVERHEAD
            # 尽量保留问题全文，超长提问也要给回答留出空间。
            answer_cost = estimate_tokens(answer["content"])
            prompt = _excerpt(question["content"], space - min(answer_cost, space // 2))
            reply = _excerpt(answer["content"], space - estimate_tokens(prompt))
            if prompt and reply:
                self.turns.append([{**question, "content": prompt}, {**answer, "content": reply}])
        return False

    def messages(self) -> list[dict]:
        return [message for turn in reversed(self.turns) for message in turn]


def fit_history(history: list[dict], budget: int) -> list[dict]:
    """按实际系统提示词、工具和问题复核窗口，也覆盖直接调用主 Agent 的评测入口。"""
    window = HistoryWindow(budget)
    end = len(history)
    while end:
        start = end - 1
        while start and history[start]["role"] != "user":
            start -= 1
        if not window.add(history[start:end]):
            break
        end = start
    return window.messages()

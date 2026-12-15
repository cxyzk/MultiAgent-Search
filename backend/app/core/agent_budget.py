"""一次提问的调用预算，父 Agent、子 Agent 和查询改写共用。"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar

from app.core.config import settings


class ModelBudgetExceeded(Exception):
    pass


class ModelCallTimeout(Exception):
    pass


class AgentBudget:
    def __init__(self) -> None:
        self.model_calls_left = settings.agent_max_model_calls
        self.tool_calls_left = settings.agent_max_tool_calls
        self.model_slots = asyncio.Semaphore(settings.agent_model_concurrency)
        self.tool_slots = asyncio.Semaphore(settings.agent_tool_concurrency)

    @asynccontextmanager
    async def model_call(self, *, reserve_final: bool) -> AsyncIterator[asyncio.Timeout]:
        async with self.model_slots:
            if self.model_calls_left <= int(reserve_final):
                raise ModelBudgetExceeded("模型调用预算已用完")
            self.model_calls_left -= 1
            timeout = asyncio.timeout(settings.agent_model_timeout)
            try:
                async with timeout:
                    yield timeout
            except TimeoutError as exc:
                if timeout.expired():
                    raise ModelCallTimeout("模型响应超时：长时间未收到数据") from exc
                raise

    def take_tool_call(self) -> bool:
        if self.tool_calls_left == 0:
            return False
        self.tool_calls_left -= 1
        return True


current_budget: ContextVar[AgentBudget | None] = ContextVar("current_budget", default=None)

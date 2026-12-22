import asyncio
import json
import logging
import time
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any, Awaitable, Callable, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from app.core.agent_budget import AgentBudget, ModelBudgetExceeded, ModelCallTimeout, current_budget
from app.core.config import settings
from app.core.llm import get_llm_client
from app.core.usage import run_recorded
from app.modules.memory.context_builder import HistoryLoader
from .trace import trace_step

logger = logging.getLogger(__name__)

MAX_ROUNDS = 8


#运行注解
ProgressCallback = Callable[[dict], Awaitable[None]]
TokenCallback = Callable[[str], Awaitable[None]]   # 每收到一小段文本调一次
MessageCallback = Callable[[dict], Awaitable[None]]


async def execute_tool(tool_call, ctx: "AgentContext") -> str:
    """执行工具并返回可被模型读取的结果。"""
    func_name = tool_call.function.name
    func = ctx.tool_map.get(func_name)
    async with trace_step(ctx.agent_name, func_name if func else "unknown_tool") as step:
        try:
            if not ctx.budget.take_tool_call():
                step.status = "error"
                return json.dumps({"error": "工具调用预算已用完"}, ensure_ascii=False)
            if func is None:
                step.status = "error"
                return json.dumps({"error": f"未知工具：{func_name}"}, ensure_ascii=False)
            args = json.loads(tool_call.function.arguments)
            if func_name in ctx.delegating_tools:
                async def child_progress(payload: dict) -> None:
                    await ctx.on_progress({key: value for key, value in payload.items() if key != "args"})

                result = await func(**args, on_progress=child_progress) if ctx.on_progress else await func(**args)
            else:
                async with ctx.budget.tool_slots:
                    async with asyncio.timeout(settings.agent_tool_timeout):
                        result = await func(**args)
            if isinstance(result, dict):
                if result.get("error") or result.get("status") == "error":
                    step.status = "error"
                elif result.get("status") == "partial":
                    step.status = "partial"
                elif result.get("status") == "empty":
                    step.status = "empty"
                items = result.get("results") if func_name in {"kb_search", "tavily_search"} else result.get("sources")
                if isinstance(items, list):
                    step.count = len(items)
                    if not items and step.status == "done":
                        step.status = "empty"
            return json.dumps(result, ensure_ascii=False)
        except TimeoutError:
            step.status = "timeout"
            logger.warning("工具 %s 执行超时", func_name)
            error = f"工具 {func_name} 执行超时"
        except ModelCallTimeout as exc:
            step.status = "timeout"
            error = str(exc)
        except ModelBudgetExceeded as exc:
            step.status = "error"
            error = str(exc)
        except Exception:
            step.status = "error"
            logger.warning("工具 %s 执行失败", func_name, exc_info=True)
            error = f"工具 {func_name} 执行失败"
        return json.dumps({"error": error}, ensure_ascii=False)


async def _call_model(messages, tools, on_token, agent_name: str = "agent",
                      deep_think: bool = False, on_reasoning=None,
                      timeout: asyncio.Timeout | None = None):
    async def request(state):
        return await _request_model(state, messages, tools, on_token, agent_name, deep_think, on_reasoning, timeout)

    return await run_recorded(agent_name, request, timeout=timeout)


async def _request_model(state, messages, tools, on_token, agent_name: str = "agent",
                      deep_think: bool = False, on_reasoning=None,
                      timeout: asyncio.Timeout | None = None):
    """调一次 LLM，返回 (content, tool_calls, 放回 messages 用的 assistant 消息)。

    on_token 非空时走流式：content 增量实时转发给调用方，
    tool_calls 的增量碎片按 index 分桶拼装。
    deep_think=True 时 reasoning_effort="high"（思考 token ~77→180），
    False 时 reasoning_effort="none"（不产出 reasoning_content，省 token 也更快）。
    on_reasoning 非空时把 reasoning_content（思考过程）单独转发，不和正文混在一起。
    每次调用都会把 token 用量/耗时记到 llm_calls 表（观测失败不影响主流程）。
    """
    # 思考强度：关闭时不产出 reasoning_content（reasoning_effort=none，实测 completion 16→9），
    # 开启时用 high（实测思考 token ~77→180）。两者是同一个参数的不同档位，切换成本为零。
    extra_body = {"reasoning_effort": "high" if deep_think else "none"}

    client = get_llm_client().with_options(max_retries=0)
    if on_token is None:
        resp = await client.chat.completions.create(
            model=settings.llm_model,
            messages=messages,
            extra_body=extra_body,
            **({"tools": tools, "tool_choice": "auto"} if tools else {}),
        )
        state.update(started=True, usage=resp.usage)
        msg = resp.choices[0].message
        if on_reasoning and getattr(msg, "reasoning_content", None):
            await on_reasoning(msg.reasoning_content)
        return msg.content, msg.tool_calls, msg.model_dump(exclude_unset=True)
    content_parts: list[str] = []
    #工具拼装
    tc_buf: dict[int, dict] = {}  # index -> {"id", "name", "arguments"}

    stream = await client.chat.completions.create(
        model=settings.llm_model,
        messages=messages,
        extra_body=extra_body,
        **({"tools": tools, "tool_choice": "auto"} if tools else {}),
        stream=True,
        stream_options={"include_usage": True},   # ★ 让最后一个 chunk 带 usage
    )
    state["started"] = True
    async with stream:
        async for chunk in stream:
            if timeout is not None:
                timeout.reschedule(asyncio.get_running_loop().time() + settings.agent_model_timeout)
            if getattr(chunk, "usage", None):          # ★ 先捕获（这个 chunk 的 choices 是空的）
                state["usage"] = chunk.usage
            if not chunk.choices:
                continue  # 某些服务商最后一个 chunk 的 choices 是空的
            delta = chunk.choices[0].delta
            # 思考过程单独转发（DeepSeek 的 reasoning_content 字段，和正文分开发）
            if on_reasoning and getattr(delta, "reasoning_content", None):
                await on_reasoning(delta.reasoning_content)
            if delta.content:
                content_parts.append(delta.content)
                await on_token(delta.content)  # ← 直播：收到就转发
            for tc in delta.tool_calls or []:
                slot = tc_buf.setdefault(tc.index, {"id": "", "name": "", "arguments": ""})
                if tc.id:
                    slot["id"] = tc.id
                if tc.function and tc.function.name:
                    slot["name"] = tc.function.name
                if tc.function and tc.function.arguments:
                    slot["arguments"] += tc.function.arguments  # 累加，不是覆盖！

    content = "".join(content_parts)

    tool_calls = [
        SimpleNamespace(id=s["id"],
                        function=SimpleNamespace(name=s["name"], arguments=s["arguments"]))
        for s in tc_buf.values()
    ]
    # 放回 messages 的必须是纯 dict：SimpleNamespace 下次请求序列化会出问题
    assistant_msg: dict = {"role": "assistant", "content": content}
    if tool_calls:
        assistant_msg["tool_calls"] = [
            {"id": s["id"], "type": "function",
             "function": {"name": s["name"], "arguments": s["arguments"]}}
            for s in tc_buf.values()
        ]
    return content, tool_calls, assistant_msg


class AgentState(TypedDict):
    messages: list[dict]
    tool_calls: list[Any]
    rounds: int
    answer: str | None


@dataclass(frozen=True)
class AgentContext:
    tools: list[dict]
    tool_map: dict
    delegating_tools: frozenset[str]
    budget: AgentBudget
    is_root: bool
    agent_name: str
    deep_think: bool
    on_progress: ProgressCallback | None
    on_token: TokenCallback | None
    on_message: MessageCallback | None
    on_reasoning: TokenCallback | None

    async def report(self, payload: dict) -> None:
        if self.on_progress:
            await self.on_progress({**payload, "agent": self.agent_name})

    async def model(self, messages: list[dict], *, finalize: bool = False):
        async with self.budget.model_call(reserve_final=not self.is_root) as timeout:
            tools = None
            reserve = 0 if self.is_root else 1
            if not finalize and self.budget.model_calls_left > reserve and self.budget.tool_calls_left:
                tools = self.tools
            return await _call_model(
                messages, tools, self.on_token, agent_name=self.agent_name,
                deep_think=self.deep_think, on_reasoning=self.on_reasoning, timeout=timeout,
            )


async def call_model(state: AgentState, runtime: Runtime[AgentContext]) -> dict:
    ctx = runtime.context
    content, tool_calls, assistant_msg = await ctx.model(state["messages"])
    if ctx.on_message:
        await ctx.on_message(assistant_msg)
    return {
        "messages": [*state["messages"], assistant_msg],
        "tool_calls": tool_calls or [],
        "rounds": state["rounds"] + 1,
        "answer": content,
    }


def after_model(state: AgentState) -> Literal["tools", "__end__"]:
    return "tools" if state["tool_calls"] else END


async def call_tools(state: AgentState, runtime: Runtime[AgentContext]) -> dict:
    ctx = runtime.context
    tool_calls = state["tool_calls"]
    await ctx.report({
        "type": "progress",
        "round": state["rounds"],
        "tools": [call.function.name for call in tool_calls],
        "args": [call.function.arguments for call in tool_calls],
    })
    async with asyncio.TaskGroup() as group:
        results = [group.create_task(execute_tool(call, ctx)) for call in tool_calls]
    messages = list(state["messages"])
    for tool_call, task in zip(tool_calls, results):
        result = task.result()
        tool_msg = {"role": "tool", "tool_call_id": tool_call.id, "content": result}
        messages.append(tool_msg)
        if ctx.on_message:
            await ctx.on_message(tool_msg)
        await ctx.report({"type": "tool_result", "tool": tool_call.function.name})

        parsed = json.loads(result)
        if isinstance(parsed, dict) and parsed.get("citations"):
            await ctx.report({
                "type": "citations",
                "tool": tool_call.function.name,
                "items": parsed["citations"],
            })
    return {"messages": messages, "tool_calls": []}


def after_tools(state: AgentState) -> Literal["model", "finalize"]:
    return "finalize" if state["rounds"] >= MAX_ROUNDS else "model"


async def finalize(state: AgentState, runtime: Runtime[AgentContext]) -> dict:
    ctx = runtime.context
    content, _, _ = await ctx.model(state["messages"], finalize=True)
    assistant_msg = {"role": "assistant", "content": content}
    if ctx.on_message:
        await ctx.on_message(assistant_msg)
    return {"messages": [*state["messages"], assistant_msg], "answer": content}


def build_graph():
    graph = StateGraph(AgentState, context_schema=AgentContext)
    graph.add_node("model", call_model)
    graph.add_node("tools", call_tools)
    graph.add_node("finalize", finalize)
    graph.add_edge(START, "model")
    graph.add_conditional_edges("model", after_model)
    graph.add_conditional_edges("tools", after_tools)
    graph.add_edge("finalize", END)
    return graph.compile()


agent_graph = build_graph()


async def run_agent_graph(
    system_prompt: str,
    tools: list[dict],
    tool_map: dict,
    query: str,
    on_progress: ProgressCallback | None = None,
    agent_name: str = "agent",
    history: list[dict] | None = None,
    on_token: TokenCallback | None = None,
    on_message: MessageCallback | None = None,
    deep_think: bool = False,
    on_reasoning: TokenCallback | None = None,
    *,
    delegating_tools: frozenset[str] = frozenset(),
    history_loader: HistoryLoader | None = None,
    history_tokens: int = 0,
) -> str:
    parent_budget = current_budget.get()
    budget = parent_budget or AgentBudget()

    async def invoke():
        previous = await history_loader(history_tokens, budget) if history_loader else history
        return await agent_graph.ainvoke(
            {
                "messages": [
                    {"role": "system", "content": system_prompt},
                    *(previous or []),
                    {"role": "user", "content": query},
                ],
                "tool_calls": [],
                "rounds": 0,
                "answer": None,
            },
            # 一轮最多执行两个节点，留出收尾节点和终止判断的步数。
            config={"recursion_limit": 2 * MAX_ROUNDS + 3},
            context=AgentContext(
                tools=tools, tool_map=tool_map, agent_name=agent_name, deep_think=deep_think,
                delegating_tools=delegating_tools, budget=budget, is_root=parent_budget is None,
                on_progress=on_progress, on_token=on_token, on_message=on_message,
                on_reasoning=on_reasoning,
            ),
        )

    if parent_budget is None:
        token = current_budget.set(budget)
        try:
            async with asyncio.timeout(settings.agent_task_timeout):
                state = await invoke()
        finally:
            current_budget.reset(token)
    else:
        state = await invoke()
    return state["answer"] or ""


"""独立联网搜索子图。每次调用最多一次初搜和一次补搜。"""
import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from openai import APIError
from pydantic import BaseModel, Field, HttpUrl, ValidationError

from app.core.agent_budget import AgentBudget, ModelBudgetExceeded, ModelCallTimeout, current_budget
from app.core.config import settings
from .. import graph
from ..prompts import SEARCH_AGENT_PROMPT_TEMPLATE, render
from ..utils.trace import attach_result, hostname_of, trace_step
from ..tools.fetch_url import fetch_url
from ..tools.schemas import TavilySearchArgs
from ..tools.tavily_search import tavily_search

logger = logging.getLogger(__name__)


class SearchPlan(TavilySearchArgs):
    query: str = Field(min_length=1, max_length=400)
    alternative: str = Field(default="", max_length=400)


class Source(BaseModel):
    title: str
    url: HttpUrl
    content: str
    published_date: str | None = None


class Assessment(BaseModel):
    sufficient: bool
    summary: str = Field(max_length=1500)
    source_ids: list[int] = Field(max_length=6)
    gap: str = Field(default="", max_length=400)
    follow_up: str = Field(default="", max_length=400)
    fetch_source_id: int | None = Field(default=None, ge=1)


class SearchResult(BaseModel):
    status: Literal["complete", "partial", "empty", "error"]
    summary: str
    sources: list[Source]
    queries: list[str]
    limitations: list[str]


class SearchState(TypedDict):
    question: str
    plan: SearchPlan
    queries: list[str]
    sources: list[Source]
    assessment: Assessment | None
    warnings: list[str]
    next_query: str
    added_sources: bool
    fetch_source_id: int | None
    fetched_page: bool
    page_read: bool
    result: SearchResult


@dataclass(frozen=True)
class SearchContext:
    budget: AgentBudget
    prompt: str
    progress: graph.ProgressCallback | None

    async def ask(self, question: str, payload: dict, schema: type[BaseModel]):
        messages = [
            {"role": "system", "content": self.prompt},
            {"role": "user", "content": question},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))},
        ]
        try:
            async with self.budget.model_call(reserve_final=True) as timeout:
                content, _, _ = await graph._call_model(
                    messages, None, None, agent_name="search_agent", timeout=timeout,
                )
            raw = (content or "").strip()
            if raw.startswith("```"):
                raw = raw.partition("\n")[2].removesuffix("```").strip()
            return schema.model_validate_json(raw)
        except (ValidationError, ModelBudgetExceeded, ModelCallTimeout, APIError, TimeoutError) as exc:
            logger.info("搜索模型降级 %s: %s", schema.__name__, type(exc).__name__)
            return None


async def plan_search(state: SearchState, runtime: Runtime[SearchContext]) -> dict:
    question = state["question"]
    async with trace_step("search_agent", "plan", detail=question[:120]) as step:
        plan = await runtime.context.ask(question, {"stage": "plan"}, SearchPlan)
        if not plan or not plan.query.strip():
            step.status = "partial"
            plan = SearchPlan(query=question[:400])
        step.detail = plan.query.strip()
        step.output = plan.query.strip()
    return {"plan": plan, "next_query": plan.query.strip()}


def merge_sources(previous: list[Source], rows: list) -> list[Source]:
    sources = list(previous)
    seen = {str(item.url).split("#", 1)[0] for item in sources}
    for row in rows[:3]:
        if not isinstance(row, dict):
            continue
        content = row.get("content")
        if not isinstance(content, str) or not content.strip():
            continue
        try:
            source = Source(
                title=(row.get("title") or "")[:200] if isinstance(row.get("title"), str) else "",
                url=row.get("url"), content=content.strip()[:1200],
                published_date=row.get("published_date") or None,
            )
        except ValidationError:
            continue
        key = str(source.url).split("#", 1)[0]
        if key not in seen:
            seen.add(key)
            sources.append(source)
    return sources


async def search_web(state: SearchState, runtime: Runtime[SearchContext]) -> dict:
    ctx = runtime.context
    stage = "supplement" if state["queries"] else "search"
    query = state["next_query"]
    plan = state["plan"]
    args = TavilySearchArgs(query=query, topic=plan.topic, days=plan.days).model_dump()
    async with trace_step("search_agent", stage, detail=query, args=args) as step:
        if not ctx.budget.take_tool_call():
            step.status = "error"
            step.error = "工具预算不足"
            return {"warnings": [*state["warnings"], "工具预算不足"], "next_query": "", "added_sources": False}
        queries = [*state["queries"], query]
        if ctx.progress:
            await ctx.progress({"type": "progress", "agent": "search_agent", "round": len(queries),
                                "tools": ["tavily_search"], "args": [json.dumps(args, ensure_ascii=False)]})
        try:
            async with ctx.budget.tool_slots:
                async with asyncio.timeout(settings.agent_tool_timeout):
                    response = await tavily_search(**args)
        except TimeoutError:
            step.status = "timeout"
            response = {"error": "搜索超时"}
        if ctx.progress:
            await ctx.progress({"type": "tool_result", "agent": "search_agent", "tool": "tavily_search"})
        warnings = list(state["warnings"])
        rows = response.get("results") if isinstance(response, dict) else None
        if not isinstance(rows, list):
            if step.status == "done":
                step.status = "error"
            warnings.append(f"第 {len(queries)} 次搜索服务不可用")
            rows = []
        sources = merge_sources(state["sources"], rows)
        step.count = len(sources) - len(state["sources"])
        if step.status == "done" and not step.count:
            step.status = "empty"
        added = [item.model_dump(mode="json") for item in sources[len(state["sources"]):]]
        payload = {"results": added}
        if isinstance(response, dict) and isinstance(response.get("error"), str):
            payload["error"] = response["error"]
        attach_result(step, payload)
        return {"queries": queries, "sources": sources, "added_sources": step.count > 0,
                "warnings": warnings, "next_query": ""}


def normalize(query: str) -> str:
    return "".join(query.casefold().split())


def assessment_source(item: Source, question: str) -> dict:
    """Use bounded excerpts for review only, preserving the original for citations."""
    data = item.model_dump(mode="json", exclude_none=True)
    body = item.content
    if len(body) <= 900:
        return data
    from app.modules.knowledge.retrieval.retriever import tokenize
    terms = set(tokenize(question))
    windows = [body[i:i + 400] for i in range(260, len(body) - 220, 320)]
    focus = max(windows, key=lambda s: sum(len(t) for t in terms if t in s.casefold()))
    data["content"] = "…".join([body[:260], focus, body[-220:]])
    return data


async def assess(state: SearchState, runtime: Runtime[SearchContext]) -> dict:
    sources = state["sources"]
    queries = state["queries"]
    ctx = runtime.context
    # Leave room for evaluating the fetched page and for the parent's final reply.
    can_fetch = (not state["fetched_page"] and ctx.budget.tool_calls_left > 0
                 and ctx.budget.model_calls_left > 2)
    async with trace_step("search_agent", "assess", detail=state["question"][:120]) as step:
        review = await ctx.ask(state["question"], {
            "stage": "assess", "queries": queries,
            "can_fetch_page": can_fetch,
            "sources": [assessment_source(item, state["question"]) for item in sources],
        }, Assessment)
        if review and any(i < 1 or i > len(sources) for i in review.source_ids):
            review = None
        if not review or not review.sufficient or not review.source_ids or not review.summary.strip():
            step.status = "partial"
        if review and review.summary.strip():
            step.output = review.summary.strip()[:800]
            step.count = len(review.source_ids)
    update = {"fetch_source_id": None}
    if review and review.source_ids and review.summary.strip():
        update["assessment"] = review
        if review.sufficient:
            update["next_query"] = ""
            return update
        if can_fetch and review.fetch_source_id in review.source_ids:
            update["fetch_source_id"] = review.fetch_source_id
    elif review and not review.source_ids and not state["assessment"]:
        # 评估明确排除的无关网页不能作为降级证据返回。
        update["sources"] = []
    if len(queries) == 1:
        candidates = [review.follow_up if review else "", state["plan"].alternative, state["question"]]
        for query in candidates:
            if query.strip() and normalize(query) != normalize(queries[0]) and len(query) <= 400:
                update["next_query"] = query.strip()
                break
    return update


def after_assessment(state: SearchState) -> Literal["fetch_page", "supplement", "finish"]:
    if state["fetch_source_id"] is not None:
        return "fetch_page"
    if len(state["queries"]) == 1 and state["next_query"]:
        return "supplement"
    return "finish"


async def fetch_page(state: SearchState, runtime: Runtime[SearchContext]) -> dict:
    ctx = runtime.context
    update = {"fetched_page": True, "fetch_source_id": None}
    index = state["fetch_source_id"] - 1
    sources = list(state["sources"])
    source = sources[index]
    url = str(source.url)
    async with trace_step(
        "search_agent", "fetch_url",
        detail=hostname_of(url) or url[:120], args={"url": url},
    ) as step:
        if not ctx.budget.take_tool_call():
            step.status = "error"
            step.error = "工具预算不足"
            return update
        try:
            async with ctx.budget.tool_slots:
                async with asyncio.timeout(settings.agent_tool_timeout):
                    response = await fetch_url(url)
        except TimeoutError:
            step.status = "timeout"
            step.error = "读取网页超时"
            return update
        if "error" in response:
            step.status = "error"
            attach_result(step, response)
            return update
        attach_result(step, {"url": url, "title": source.title, "content": response.get("content", "")[:800]})
        step.sources = [{"title": source.title[:80], "url": url[:500], "domain": hostname_of(url) or ""}]
        sources[index] = source.model_copy(update={
            "content": f"{source.content}\n\n网页正文节选：\n{response['content'][:4000]}",
        })
    return {**update, "sources": sources, "page_read": True}


def after_fetch_page(state: SearchState) -> Literal["assess", "supplement", "finish"]:
    if state["page_read"]:
        return "assess"
    if len(state["queries"]) == 1 and state["next_query"]:
        return "supplement"
    return "finish"


def after_search(state: SearchState) -> Literal["assess", "finish"]:
    return "assess" if state["queries"] else "finish"


def after_supplement(state: SearchState) -> Literal["assess", "finish"]:
    return "assess" if state["added_sources"] else "finish"


def finish(state: SearchState) -> dict:
    review = state["assessment"]
    sources = state["sources"]
    limitations = list(state["warnings"])
    summary = ""
    if review:
        sources = [sources[i-1] for i in dict.fromkeys(review.source_ids)]
        summary = review.summary
        status = "complete" if review.sufficient else "partial"
        if not review.sufficient:
            limitations.append(review.gap or "仅覆盖部分问题")
    elif sources:
        status = "partial"
        limitations.append("来源相关性尚未确认，请根据原文片段判断")
    else:
        status = "error" if limitations else "empty"
        limitations.append("未取得可引用的搜索结果")
    return {"result": SearchResult(status=status, summary=summary, sources=sources,
                                   queries=state["queries"], limitations=limitations)}


def build_search_graph():
    builder = StateGraph(SearchState, context_schema=SearchContext)
    builder.add_node("plan", plan_search)
    builder.add_node("search", search_web)
    builder.add_node("assess", assess)
    builder.add_node("fetch_page", fetch_page)
    builder.add_node("supplement", search_web)
    builder.add_node("finish", finish)
    builder.add_edge(START, "plan")
    builder.add_edge("plan", "search")
    builder.add_conditional_edges("search", after_search)
    builder.add_conditional_edges("assess", after_assessment)
    builder.add_conditional_edges("fetch_page", after_fetch_page)
    builder.add_conditional_edges("supplement", after_supplement)
    builder.add_edge("finish", END)
    return builder.compile(checkpointer=False)


search_graph = build_search_graph()


async def run_search_agent(query: str, on_progress=None) -> dict:
    now = datetime.now()
    today = f"{now:%Y-%m-%d} 周" + "一二三四五六日"[now.weekday()]
    ctx = SearchContext(current_budget.get() or AgentBudget(),
                        render(SEARCH_AGENT_PROMPT_TEMPLATE, today=today), on_progress)
    async with asyncio.timeout(settings.agent_task_timeout):
        state = await search_graph.ainvoke(
            {"question": query, "queries": [], "sources": [], "warnings": [], "assessment": None,
             "next_query": "", "fetch_source_id": None, "fetched_page": False, "page_read": False},
            context=ctx,
        )
    return state["result"].model_dump(mode="json")

"""User-facing execution steps, scoped to the active task and branch."""

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from time import perf_counter
from typing import Any, Literal
from urllib.parse import urlparse
from uuid import uuid4

StepStatus = Literal["done", "partial", "empty", "error", "timeout", "interrupted"]
trace_sink: ContextVar[Callable[[dict], Awaitable[None]] | None] = ContextVar(
    "agent_trace_sink", default=None,
)
_parent_step: ContextVar[str | None] = ContextVar("agent_trace_parent", default=None)

_DETAIL_KEYS = ("query", "url", "city", "name", "title", "text")
_MAX_DETAIL = 120
_MAX_ARGS = 800
_MAX_OUTPUT = 800
_MAX_SOURCES = 8


@dataclass
class TraceOutcome:
    status: StepStatus = "done"
    count: int | None = None
    detail: str | None = None
    args: Any = None
    output: str | None = None
    sources: list[dict[str, str]] = field(default_factory=list)
    error: str | None = None


def clip_text(value: Any, limit: int) -> str | None:
    if value is None:
        return None
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    text = text.strip()
    if not text:
        return None
    return text if len(text) <= limit else text[: limit - 1] + "…"


def hostname_of(url: str) -> str | None:
    try:
        host = urlparse(url).hostname
    except ValueError:
        return None
    if not host:
        return None
    return host[4:] if host.startswith("www.") else host


def detail_from_args(step: str, args: Any) -> str | None:
    if not isinstance(args, dict):
        return clip_text(args, _MAX_DETAIL)
    if step in {"fetch_url"} and isinstance(args.get("url"), str):
        return hostname_of(args["url"]) or clip_text(args["url"], _MAX_DETAIL)
    for key in _DETAIL_KEYS:
        value = args.get(key)
        if isinstance(value, str) and value.strip():
            if key == "url":
                return hostname_of(value) or clip_text(value, _MAX_DETAIL)
            return clip_text(value, _MAX_DETAIL)
    if isinstance(args.get("source_number"), int):
        return f"#{args['source_number']}"
    return None


def sources_from_result(result: Any) -> list[dict[str, str]]:
    if not isinstance(result, dict):
        return []
    rows = result.get("results")
    if not isinstance(rows, list):
        rows = result.get("sources")
    if not isinstance(rows, list):
        return []
    sources: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        url = row.get("url")
        if not isinstance(url, str) or not url.strip():
            continue
        key = url.split("#", 1)[0]
        if key in seen:
            continue
        seen.add(key)
        title = row.get("title") if isinstance(row.get("title"), str) else ""
        domain = hostname_of(url) or ""
        sources.append({"title": title[:80], "url": url[:500], "domain": domain})
        if len(sources) >= _MAX_SOURCES:
            break
    return sources


def attach_result(outcome: TraceOutcome, result: Any) -> None:
    if isinstance(result, dict):
        if isinstance(result.get("error"), str) and result["error"].strip():
            outcome.error = clip_text(result["error"], 200)
        sources = sources_from_result(result)
        if sources:
            outcome.sources = sources
        summary = result.get("summary")
        if isinstance(summary, str) and summary.strip():
            outcome.output = clip_text(summary, _MAX_OUTPUT)
        elif outcome.error:
            outcome.output = outcome.error
        else:
            outcome.output = clip_text(result, _MAX_OUTPUT)
    else:
        outcome.output = clip_text(result, _MAX_OUTPUT)


def _public_fields(outcome: TraceOutcome, *, detail: str | None, args: Any) -> dict:
    payload: dict[str, Any] = {}
    shown = outcome.detail or detail
    if shown:
        payload["detail"] = shown
    stored_args = outcome.args if outcome.args is not None else args
    clipped_args = clip_text(stored_args, _MAX_ARGS)
    if clipped_args:
        payload["args"] = clipped_args
    if outcome.output:
        payload["output"] = outcome.output
    if outcome.sources:
        payload["sources"] = outcome.sources
    if outcome.error:
        payload["error"] = outcome.error
    return payload


@asynccontextmanager
async def trace_step(
    agent: str, step: str, *, detail: str | None = None, args: Any = None,
) -> AsyncIterator[TraceOutcome]:
    outcome = TraceOutcome(detail=detail, args=args)
    sink = trace_sink.get()
    if sink is None:
        yield outcome
        return

    step_id = uuid4().hex
    event = {"step_id": step_id, "parent_step_id": _parent_step.get(),
             "agent": agent, "step": step}
    started_at = perf_counter()
    start = {**event, "status": "running"}
    if detail:
        start["detail"] = detail
    clipped_args = clip_text(args, _MAX_ARGS)
    if clipped_args:
        start["args"] = clipped_args
    await sink(start)
    parent = _parent_step.set(step_id)
    try:
        yield outcome
    except TimeoutError:
        outcome.status = "timeout"
        raise
    except Exception:
        outcome.status = "error"
        raise
    except asyncio.CancelledError:
        # The task's terminal state closes any steps interrupted by cancellation.
        outcome.status = "interrupted"
        raise
    finally:
        _parent_step.reset(parent)
        if outcome.status != "interrupted":
            await sink({
                **event, "status": outcome.status, "count": outcome.count,
                "duration_ms": int((perf_counter() - started_at) * 1000),
                **_public_fields(outcome, detail=detail, args=args),
            })

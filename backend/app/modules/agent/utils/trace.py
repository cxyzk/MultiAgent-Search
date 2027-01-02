"""User-facing execution steps, scoped to the active task and branch."""

import asyncio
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

_MAX_SOURCES = 8


@dataclass
class TraceOutcome:
    status: StepStatus = "done"
    count: int | None = None
    sources: list[dict[str, str]] = field(default_factory=list)


def hostname_of(url: str) -> str | None:
    try:
        host = urlparse(url).hostname
    except ValueError:
        return None
    if not host:
        return None
    return host[4:] if host.startswith("www.") else host


def sources_from_result(result: Any) -> list[dict[str, str]]:
    if not isinstance(result, dict):
        return []
    rows = result.get("results")
    if not isinstance(rows, list):
        rows = result.get("sources")
    if not isinstance(rows, list) and result.get("url"):
        rows = [result]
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


@asynccontextmanager
async def trace_step(agent: str, step: str) -> AsyncIterator[TraceOutcome]:
    outcome = TraceOutcome()
    sink = trace_sink.get()
    if sink is None:
        yield outcome
        return

    step_id = uuid4().hex
    event = {"step_id": step_id, "parent_step_id": _parent_step.get(),
             "agent": agent, "step": step}
    started_at = perf_counter()
    await sink({**event, "status": "running"})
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
                **({"sources": outcome.sources} if outcome.sources else {}),
            })

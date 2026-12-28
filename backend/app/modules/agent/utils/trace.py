"""User-facing execution steps, scoped to the active task and branch."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from time import perf_counter
from typing import Literal
from uuid import uuid4

StepStatus = Literal["done", "partial", "empty", "error", "timeout", "interrupted"]
trace_sink: ContextVar[Callable[[dict], Awaitable[None]] | None] = ContextVar(
    "agent_trace_sink", default=None,
)
_parent_step: ContextVar[str | None] = ContextVar("agent_trace_parent", default=None)


@dataclass
class TraceOutcome:
    status: StepStatus = "done"
    count: int | None = None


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
            await sink({**event, "status": outcome.status, "count": outcome.count,
                        "duration_ms": int((perf_counter() - started_at) * 1000)})

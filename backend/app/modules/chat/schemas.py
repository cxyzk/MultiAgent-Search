from dataclasses import dataclass
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field

from app.core.schemas import OkResponse


class TaskRequest(BaseModel):
    query: str = Field(pattern=r"\S")
    session_id: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
    )
    deep_think: bool = False
    search_preference: Literal["prefer_search"] | None = None
    timezone: str | None = Field(default=None, exclude=True)


class TaskResponse(BaseModel):
    task_id: str
    session_id: str


class RenameBody(BaseModel):
    title: str


class RenameResponse(OkResponse):
    title: str


class SessionItem(BaseModel):
    id: str
    title: str
    updated_at: AwareDatetime


class TaskUsage(BaseModel):
    memories: list[dict] | None = None
    memory_updates: list[dict] | None = None
    calls: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cache_hit_tokens: int
    llm_latency_ms: int
    reasoning_latency_ms: int | None = None
    thinking_ms: int | None = None


TaskStatus = Literal["running", "done", "error", "interrupted"]


class SessionMessage(BaseModel):
    id: int
    role: Literal["user", "assistant"]
    content: str
    created_at: AwareDatetime
    task_id: str | None = None
    task_status: TaskStatus | None = None
    has_trace: bool = False
    reasoning: str | None = None
    usage: TaskUsage | None = None
    stopped: bool = False


class MessagePage(BaseModel):
    items: list[SessionMessage]
    next_cursor: int | None = None
    has_more: bool = False


class TraceEvent(BaseModel):
    type: Literal["trace"] = "trace"
    task_id: str
    seq: int
    reasoning_offset: int | None = None
    step_id: str
    parent_step_id: str | None
    agent: str
    step: str
    status: Literal["running", "done", "partial", "empty", "error", "timeout", "interrupted"]
    duration_ms: int | None = None
    count: int | None = None
    detail: str | None = None
    args: str | None = None
    output: str | None = None
    sources: list[dict] | None = None
    error: str | None = None


class TaskTrace(BaseModel):
    status: TaskStatus
    events: list[TraceEvent]


class StopTaskResponse(BaseModel):
    task_id: str
    status: TaskStatus


class TaskItem(BaseModel):
    id: str
    status: TaskStatus
    query: str
    error: str | None
    created_at: AwareDatetime
    finished_at: AwareDatetime | None
    deep_think: bool | None = None
    interrupt_reason: str | None = None


@dataclass(frozen=True)
class RetryRequest:
    session_id: str
    last_id: str
    timezone: str | None = None

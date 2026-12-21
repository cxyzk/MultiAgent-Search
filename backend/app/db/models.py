from sqlalchemy.dialects.postgresql import JSONB
from datetime import datetime
from sqlalchemy import CheckConstraint, Integer, DateTime, Identity, ForeignKey, Index, String, Text, LargeBinary, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, Identity(), primary_key=True)
    email: Mapped[str] = mapped_column(String(254), nullable=False, unique=True)
    __table_args__ = (
        CheckConstraint(
            "email = lower(email) AND email ~ '^[^[:space:]@]+@[^[:space:]@]+[.][^[:space:]@]+$'",
            name="ck_users_email_format",
        ),
    )
    display_name: Mapped[str] = mapped_column(String(64))
    role: Mapped[str] = mapped_column(String(16), default="user")
    memory_enabled: Mapped[bool] = mapped_column(server_default="true")
    password_hash: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(default=False)


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class Session(Base):
    """会话：title 取首条用户消息，供侧边栏展示"""
    __tablename__ = "sessions"
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    # uuid生成的会话id
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(64), default='')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class UserMemory(Base):
    __tablename__ = "user_memories"

    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(String(512))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SessionMemory(Base):
    __tablename__ = "session_memories"

    session_id: Mapped[str] = mapped_column(
        ForeignKey("sessions.id", ondelete="CASCADE"), primary_key=True,
    )
    state_json: Mapped[dict] = mapped_column(JSONB)
    last_message_id: Mapped[int]
    token_count: Mapped[int]
    version: Mapped[int]
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(String(64), ForeignKey("sessions.id", ondelete="CASCADE"))
    task_id: Mapped[str | None] = mapped_column(
        ForeignKey("tasks.id", ondelete="SET NULL"), index=True
    )
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    tool_calls: Mapped[list[dict] | None] = mapped_column(JSONB(none_as_null=True))
    tool_call_id: Mapped[str | None] = mapped_column(String(64))
    # 展示用：思考过程（多轮合并）与任务用量汇总 JSON，只落在最终回答那条上
    reasoning: Mapped[str | None] = mapped_column(Text)
    usage_json: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    reference_urls: Mapped[list[str] | None] = mapped_column(JSONB(none_as_null=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    # 最热的查询是"取某会话最近 N 条"，这个联合索引刚好覆盖
    __table_args__ = (Index("idx_msg_session", "session_id", "id"),)


class Task(Base):
    """任务：一次提问的执行记录，status = running / done / error / interrupted"""
    __tablename__ = "tasks"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("sessions.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(16))
    query: Mapped[str] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("idx_task_session", "session_id", "created_at"),)


class TaskTraceEvent(Base):
    __tablename__ = "task_trace_events"

    task_id: Mapped[str] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True,
    )
    seq: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    step_id: Mapped[str] = mapped_column(String(64))
    parent_step_id: Mapped[str | None] = mapped_column(String(64))
    agent: Mapped[str] = mapped_column(String(64))
    step: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))
    duration_ms: Mapped[int | None]
    payload: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (Index("idx_trace_task_step", "task_id", "step_id", "seq"),)

    @classmethod
    def from_event(cls, task_id: str, seq: int, event: dict):
        extra = event.copy()
        return cls(
            task_id=task_id, seq=seq, step_id=extra.pop("step_id"),
            parent_step_id=extra.pop("parent_step_id"), agent=extra.pop("agent"),
            step=extra.pop("step"), status=extra.pop("status"),
            duration_ms=extra.pop("duration_ms", None), payload=extra,
        )

    def as_event(self) -> dict:
        event = {
            **self.payload, "type": "trace", "task_id": self.task_id, "seq": self.seq,
            "step_id": self.step_id, "parent_step_id": self.parent_step_id,
            "agent": self.agent, "step": self.step, "status": self.status,
        }
        if self.duration_ms is not None:
            event["duration_ms"] = self.duration_ms
        return event


class Document(Base):
    """知识库文档"""
    __tablename__ = "documents"
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    is_shared: Mapped[bool] = mapped_column(default=False, server_default="false")
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(256))
    source: Mapped[str | None] = mapped_column(String(256))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DocumentIndex(Base):
    """文档不可变，索引版本同时用于跨存储校验和分配切片 ID。"""
    __tablename__ = "document_indexes"
    version: Mapped[int] = mapped_column(Integer, Identity(), primary_key=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), unique=True)
    state: Mapped[str] = mapped_column(String(16))
    chunk_count: Mapped[int]
    vector_count: Mapped[int]
    vector_model: Mapped[str] = mapped_column(String(256))
    vector_collection: Mapped[str] = mapped_column(String(128))
    legacy: Mapped[bool]


class Chunk(Base):
    __tablename__ = "chunks"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    document_id: Mapped[str] = mapped_column(String(64), ForeignKey("documents.id", ondelete="CASCADE"))
    seq: Mapped[int] = mapped_column()
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[bytes | None] = mapped_column(LargeBinary)

    __table_args__ = (Index("idx_chunk_doc", "document_id"),)


class LlmCall(Base):
    call_id: Mapped[str | None] = mapped_column(String(32))
    attempt: Mapped[int] = mapped_column(server_default="1")
    status: Mapped[str] = mapped_column(String(16), server_default="success")
    error_type: Mapped[str | None] = mapped_column(String(128))
    http_status: Mapped[int | None]
    usage_known: Mapped[bool | None]
    __tablename__ = "llm_calls"
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    session_id: Mapped[str | None] = mapped_column(String(64), index=True)
    task_id: Mapped[str | None] = mapped_column(String(64), index=True)
    agent_name: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(128))
    prompt_tokens: Mapped[int] = mapped_column(default=0)
    completion_tokens: Mapped[int] = mapped_column(default=0)
    cache_hit_tokens: Mapped[int] = mapped_column(default=0)
    reasoning_tokens: Mapped[int] = mapped_column(default=0)
    latency_ms: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

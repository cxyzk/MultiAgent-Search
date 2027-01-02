import json
from importlib import import_module

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select

from app.core.context import current_user
from app.db.models import Message, Session, Task, TaskTraceEvent


async def test_clean_old_arguments_preserves_sources_and_call_order(db_session):
    migration = import_module("migrations.versions.e3d8b0294a61_remove_tool_arguments")
    db_session.add(Session(id="s", owner_id=current_user.get().id))
    await db_session.flush()
    db_session.add(Task(id="t", session_id="s", query="original", status="done"))
    await db_session.flush()
    source = {"url": "https://example.org", "content": "result"}
    calls = [{"id": key, "function": {"name": "search_agent", "arguments": "private"}} for key in ("b", "a")]
    original = json.dumps({"query": "original"})
    db_session.add_all([
        Message(session_id="s", role="user", content=original),
        Message(session_id="s", role="assistant", content="", tool_calls=calls),
        Message(session_id="s", role="tool", tool_call_id="a",
                content=json.dumps({"queries": ["private"], "sources": [source]})),
        TaskTraceEvent(task_id="t", seq=1, step_id="a", agent="main_agent", step="search_agent",
                       status="done", payload={"args": "private", "detail": "private", "count": 1,
                                               "sources": [source], "output": "summary"}),
        TaskTraceEvent(task_id="t", seq=2, step_id="p", agent="search_agent", step="plan",
                       status="done", payload={"detail": "private", "output": "private"}),
    ])
    await db_session.flush()

    def upgrade(conn):
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
            migration.upgrade()

    await (await db_session.connection()).run_sync(upgrade)
    assert await db_session.scalar(select(Message.content).where(Message.role == "user")) == original
    assert await db_session.scalar(select(Message.tool_calls).where(Message.role == "assistant")) == [
        {"id": key, "function": {"name": "search_agent"}} for key in ("b", "a")
    ]
    assert json.loads(await db_session.scalar(select(Message.content).where(Message.role == "tool"))) == {
        "sources": [source],
    }
    assert (await db_session.scalars(select(TaskTraceEvent.payload).order_by(TaskTraceEvent.seq))).all() == [
        {"count": 1, "sources": [source], "output": "summary"}, {},
    ]


async def test_clean_trace_outputs_preserves_evidence_and_status(db_session):
    migration = import_module("migrations.versions.a09c314b852d_remove_trace_outputs")
    db_session.add(Session(id="s", owner_id=current_user.get().id))
    await db_session.flush()
    db_session.add(Task(id="t", session_id="s", query="original", status="done"))
    await db_session.flush()
    source = {"title": "source", "url": "https://example.org"}
    evidence = json.dumps({"sources": [{**source, "content": "evidence"}]})
    meta = {"count": 1, "sources": [source], "reasoning_offset": 42}
    db_session.add_all([
        Message(session_id="s", role="tool", tool_call_id="a", content=evidence),
        TaskTraceEvent(task_id="t", seq=1, step_id="a", agent="main_agent", step="search_agent",
                       status="done", duration_ms=120, payload={**meta, "output": "summary"}),
        TaskTraceEvent(task_id="t", seq=2, step_id="b", agent="weather_agent", step="get_weather",
                       status="error", payload={"error": "provider response", "output": "raw data"}),
    ])
    await db_session.flush()

    def upgrade(conn):
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
            migration.upgrade()

    await (await db_session.connection()).run_sync(upgrade)
    assert await db_session.scalar(select(Message.content)) == evidence
    rows = await db_session.execute(select(TaskTraceEvent.status, TaskTraceEvent.duration_ms,
                                           TaskTraceEvent.payload).order_by(TaskTraceEvent.seq))
    assert rows.all() == [("done", 120, meta), ("error", None, {})]

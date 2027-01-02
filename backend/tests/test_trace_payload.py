from app.db.models import TaskTraceEvent
from app.modules.agent.utils.trace import (
    hostname_of, sources_from_result, trace_sink, trace_step,
)
from app.modules.chat.schemas import TraceEvent


def test_trace_helpers_keep_human_readable_fields():
    assert hostname_of("https://www.react.dev/blog") == "react.dev"
    sources = sources_from_result({
        "results": [
            {"title": "Vue 3.5", "url": "https://blog.vuejs.org/posts/vue-3-5"},
            {"title": "Vue 3.5 again", "url": "https://blog.vuejs.org/posts/vue-3-5#x"},
        ],
    })
    assert sources == [{"title": "Vue 3.5", "url": "https://blog.vuejs.org/posts/vue-3-5", "domain": "blog.vuejs.org"}]
    assert sources_from_result({"title": "Vue 3.5", "url": sources[0]["url"], "content": "body"}) == sources
    assert sources_from_result({"location": {"name": "杭州"}, "current": {"temperature_c": 8.2}}) == []


async def test_trace_step_keeps_sources_without_tool_inputs_or_outputs():
    events = []

    async def record(event):
        events.append(event)

    token = trace_sink.set(record)
    try:
        async with trace_step("main_agent", "tavily_search") as step:
            step.count = 2
            step.sources = sources_from_result({"queries": ["private search"], "results": [
                {"title": "Vue", "url": "https://blog.vuejs.org/posts/vue-3-5", "content": "notes"},
            ]})
    finally:
        trace_sink.reset(token)

    assert events[0]["status"] == "running"
    assert "private search" not in str(events)
    assert "notes" not in str(events)
    assert all(not {"args", "detail", "output", "error"}.intersection(event) for event in events)
    assert events[0]["step"] == "tavily_search"
    assert events[1]["status"] == "done"
    assert events[1]["count"] == 2
    assert events[1]["sources"][0]["domain"] == "blog.vuejs.org"
    parsed = TraceEvent.model_validate({
        "task_id": "t1", "seq": 1, "args": "legacy", "detail": "legacy",
        "output": "legacy", "error": "legacy", **events[1],
    })
    assert "legacy" not in parsed.model_dump_json()
    row = TaskTraceEvent.from_event("t1", 2, {"task_id": "t1", **events[1]})
    restored = row.as_event()
    assert restored["count"] == 2
    assert restored["sources"][0]["url"].startswith("https://blog.vuejs.org")

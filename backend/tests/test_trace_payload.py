from app.db.models import TaskTraceEvent
from app.modules.agent.utils.trace import (
    attach_result, clip_text, detail_from_args, hostname_of, sources_from_result, trace_sink, trace_step,
)
from app.modules.chat.schemas import TraceEvent


def test_trace_helpers_keep_human_readable_fields():
    assert hostname_of("https://www.react.dev/blog") == "react.dev"
    assert detail_from_args("tavily_search", {"query": "固态电池 量产"}) == "固态电池 量产"
    assert detail_from_args("fetch_url", {"url": "https://blog.vuejs.org/posts/vue-3-5"}) == "blog.vuejs.org"
    sources = sources_from_result({
        "results": [
            {"title": "Vue 3.5", "url": "https://blog.vuejs.org/posts/vue-3-5"},
            {"title": "Vue 3.5 again", "url": "https://blog.vuejs.org/posts/vue-3-5#x"},
        ],
    })
    assert sources == [{"title": "Vue 3.5", "url": "https://blog.vuejs.org/posts/vue-3-5", "domain": "blog.vuejs.org"}]
    assert clip_text("abcdef", 4) == "abc…"


async def test_trace_step_emits_optional_detail_without_breaking_old_fields():
    events = []

    async def record(event):
        events.append(event)

    token = trace_sink.set(record)
    try:
        async with trace_step("main_agent", "tavily_search", detail="Vue 3.5", args={"query": "Vue 3.5"}) as step:
            step.count = 2
            attach_result(step, {"results": [
                {"title": "Vue", "url": "https://blog.vuejs.org/posts/vue-3-5", "content": "notes"},
            ]})
    finally:
        trace_sink.reset(token)

    assert events[0]["status"] == "running"
    assert events[0]["detail"] == "Vue 3.5"
    assert events[0]["step"] == "tavily_search"
    assert events[1]["status"] == "done"
    assert events[1]["count"] == 2
    assert events[1]["sources"][0]["domain"] == "blog.vuejs.org"
    parsed = TraceEvent.model_validate({
        "task_id": "t1", "seq": 1, **events[1],
    })
    assert parsed.detail == "Vue 3.5"
    row = TaskTraceEvent.from_event("t1", 2, {"task_id": "t1", **events[1]})
    restored = row.as_event()
    assert restored["detail"] == "Vue 3.5"
    assert restored["sources"][0]["url"].startswith("https://blog.vuejs.org")

"""Remove historical tool inputs while preserving results and source associations."""
import json

import sqlalchemy as sa
from alembic import op

revision = "e3d8b0294a61"
down_revision = "c8e1a4b70d29"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # detail 由调用参数生成。旧版 plan 的 output 是检索词，部分搜索结果预览也会回显 queries。
    op.execute("""
        UPDATE task_trace_events SET payload = payload - ARRAY['args', 'detail']
        WHERE payload ?| ARRAY['args', 'detail']
    """)
    op.execute("""
        UPDATE task_trace_events SET payload = payload - 'output'
        WHERE payload ? 'output' AND (
            step = 'plan' OR (
                step = 'search_agent' AND payload->>'output' LIKE '{%"queries":%'
            )
        )
    """)
    op.execute("""
        UPDATE messages SET tool_calls = (
            SELECT jsonb_agg(item #- '{function,arguments}' ORDER BY ord)
            FROM jsonb_array_elements(tool_calls) WITH ORDINALITY AS calls(item, ord)
        )
        WHERE jsonb_typeof(tool_calls) = 'array'
          AND jsonb_path_exists(tool_calls, '$[*].function.arguments')
    """)

    # 工具消息是文本，只有工具返回的 JSON 对象需要去掉顶层查询字段。
    conn = op.get_bind()
    rows = conn.execute(sa.text("""
        SELECT id, content FROM messages
        WHERE role = 'tool' AND content ~ '"(query|queries|args|arguments)"[[:space:]]*:'
    """).execution_options(yield_per=100))
    for message_id, content in rows:
        try:
            result = json.loads(content)
        except json.JSONDecodeError:
            continue
        if not isinstance(result, dict):
            continue
        cleaned = {k: v for k, v in result.items() if k not in {"query", "queries", "args", "arguments"}}
        if len(cleaned) != len(result):
            conn.execute(sa.text("UPDATE messages SET content = :content WHERE id = :id"),
                         {"id": message_id, "content": json.dumps(cleaned, ensure_ascii=False)})


def downgrade() -> None:
    # 仅清理数据，已移除的参数无法恢复。
    pass

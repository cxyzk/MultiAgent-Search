"""Remove raw tool responses from execution traces, preserving message evidence."""
from alembic import op

revision = "a09c314b852d"
down_revision = "e3d8b0294a61"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        UPDATE task_trace_events
        SET payload = payload - ARRAY['output', 'error']
        WHERE payload ?| ARRAY['output', 'error']
    """)


def downgrade() -> None:
    # 仅清理历史数据，降级无法恢复已删除的输出。
    pass

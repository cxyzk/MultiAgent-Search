"""Expose step lifecycle fields and keep extra event data in JSONB."""
from alembic import op
import sqlalchemy as sa

revision = "57b4f9060e21"
down_revision = "8650a2f108b3"
branch_labels = None
depends_on = None

TABLE = "task_trace_events"


def upgrade():
    for name in ("step_id", "parent_step_id", "agent", "step"):
        op.add_column(TABLE, sa.Column(name, sa.String(64)))
    op.add_column(TABLE, sa.Column("status", sa.String(16)))
    op.add_column(TABLE, sa.Column("duration_ms", sa.Integer()))
    op.execute("""
        UPDATE task_trace_events SET
            step_id = payload->>'step_id', parent_step_id = payload->>'parent_step_id',
            agent = payload->>'agent', step = payload->>'step', status = payload->>'status',
            duration_ms = CAST(payload->>'duration_ms' AS integer),
            payload = payload - ARRAY['step_id','parent_step_id','agent','step','status','duration_ms']
    """)
    for name in ("step_id", "agent", "step", "status"):
        op.alter_column(TABLE, name, nullable=False)
    op.create_index("idx_trace_task_step", TABLE, ["task_id", "step_id", "seq"])
    op.execute("""
CREATE VIEW task_trace_steps AS
SELECT DISTINCT ON (task_id, step_id)
    task_id, step_id, parent_step_id, agent, step,
    min(seq) OVER (PARTITION BY task_id, step_id) AS start_seq,
    seq AS latest_seq, status, duration_ms
FROM task_trace_events
ORDER BY task_id, step_id, seq DESC;
    """)


def downgrade():
    op.execute("DROP VIEW task_trace_steps")
    op.drop_index("idx_trace_task_step", table_name=TABLE)
    op.execute("""
        UPDATE task_trace_events SET payload = payload || jsonb_build_object(
            'step_id', step_id, 'parent_step_id', parent_step_id,
            'agent', agent, 'step', step, 'status', status
        ) || CASE WHEN duration_ms IS NULL THEN '{}'::jsonb
                  ELSE jsonb_build_object('duration_ms', duration_ms) END
    """)
    for name in ("step_id", "parent_step_id", "agent", "step", "status", "duration_ms"):
        op.drop_column(TABLE, name)

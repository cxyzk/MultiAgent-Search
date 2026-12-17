"""Persist task execution trace events."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "f18c60eb3b72"
down_revision = "da458cc637f0"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "task_trace_events",
        sa.Column("task_id", sa.String(64), sa.ForeignKey("tasks.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("seq", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("payload", JSONB(), nullable=False),
    )


def downgrade():
    op.drop_table("task_trace_events")

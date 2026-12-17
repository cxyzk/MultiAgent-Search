"""Record when new execution trace events are written."""

import sqlalchemy as sa
from alembic import op

revision = "c2f714a934e8"
down_revision = "f18c60eb3b72"
branch_labels = None
depends_on = None


def upgrade():
    # Set the default after adding the column so existing events keep a NULL timestamp.
    op.add_column("task_trace_events", sa.Column("created_at", sa.DateTime(timezone=True), nullable=True))
    op.alter_column("task_trace_events", "created_at", server_default=sa.func.now())


def downgrade():
    op.drop_column("task_trace_events", "created_at")

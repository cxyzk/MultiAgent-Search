"""Store each session's rolling summary and its last covered message."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "09e85e7ec67a"
down_revision = "31cad6fe4580"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "session_memories",
        sa.Column("session_id", sa.String(64), sa.ForeignKey("sessions.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("state_json", JSONB(), nullable=False),
        sa.Column("last_message_id", sa.Integer(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade():
    op.drop_table("session_memories")

"""Track model attempts without retaining provider error bodies."""
import sqlalchemy as sa
from alembic import op

revision = "56ea9431c007"
down_revision = "64c350afe902"


def upgrade():
    op.add_column("llm_calls", sa.Column("call_id", sa.String(32)))
    op.add_column("llm_calls", sa.Column("attempt", sa.Integer(), server_default="1", nullable=False))
    op.add_column("llm_calls", sa.Column("status", sa.String(16), server_default="success", nullable=False))
    op.add_column("llm_calls", sa.Column("error_type", sa.String(128)))
    op.add_column("llm_calls", sa.Column("http_status", sa.Integer()))
    op.add_column("llm_calls", sa.Column("usage_known", sa.Boolean()))


def downgrade():
    for name in ("usage_known", "http_status", "error_type", "status", "attempt", "call_id"):
        op.drop_column("llm_calls", name)

"""Account-level long-term memory preference."""
from alembic import op
import sqlalchemy as sa

revision = "64c350afe902"
down_revision = "27ba305ca012"


def upgrade():
    op.add_column("users", sa.Column("memory_enabled", sa.Boolean(), server_default=sa.true(), nullable=False))


def downgrade():
    op.drop_column("users", "memory_enabled")

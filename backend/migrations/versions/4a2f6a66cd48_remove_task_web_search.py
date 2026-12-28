"""Remove the persisted per-task web search flag."""
import sqlalchemy as sa
from alembic import op

revision = "4a2f6a66cd48"
down_revision = "00d659b9f15d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("tasks", "web_search")


def downgrade() -> None:
    op.add_column("tasks", sa.Column("web_search", sa.Boolean()))

"""Remember task options and stop reasons for manual retries."""
import sqlalchemy as sa
from alembic import op

revision = "00d659b9f15d"
down_revision = "a91ce42b3d70"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("web_search", sa.Boolean()))
    op.add_column("tasks", sa.Column("deep_think", sa.Boolean()))
    op.add_column("tasks", sa.Column("interrupt_reason", sa.String(32)))


def downgrade() -> None:
    for column in ("interrupt_reason", "deep_think", "web_search"):
        op.drop_column("tasks", column)

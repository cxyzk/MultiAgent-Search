"""Persist web references in the order shown in a final answer."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "8650a2f108b3"
down_revision = "09e85e7ec67a"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("messages", sa.Column("reference_urls", JSONB(), nullable=True))


def downgrade():
    op.drop_column("messages", "reference_urls")

"""Make all published documents searchable in authenticated chats."""
from alembic import op
import sqlalchemy as sa

revision = "a91ce42b3d70"
down_revision = "93b876ceda42"


def upgrade():
    op.drop_column("documents", "is_shared")


def downgrade():
    # Individual sharing choices cannot be recovered. Restore the private default.
    op.add_column("documents", sa.Column("is_shared", sa.Boolean(), nullable=False, server_default=sa.false()))

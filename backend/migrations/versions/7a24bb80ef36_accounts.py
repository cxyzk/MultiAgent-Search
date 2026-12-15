"""Assign pre-existing data to the locked local administrator."""
from alembic import op
import sqlalchemy as sa

revision = "7a24bb80ef36"
down_revision = "2741ec0e4ae4"
tables = ("sessions", "documents", "llm_calls")


def upgrade():
    op.create_table("users",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("email", sa.String(254), unique=True),
        sa.Column("display_name", sa.String(64), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("password_hash", sa.Text()),
        sa.Column("is_active", sa.Boolean(), nullable=False))
    op.create_table("auth_sessions",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.String(64), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("expires_at", sa.DateTime(), nullable=False, index=True))
    op.execute("INSERT INTO users(id, display_name, role, is_active) VALUES ('admin','管理员','admin',false)")
    for name in tables:
        op.add_column(name, sa.Column("owner_id", sa.String(64), sa.ForeignKey("users.id")))
        op.execute(f"UPDATE {name} SET owner_id='admin' WHERE owner_id IS NULL")
        op.alter_column(name, "owner_id", nullable=False)
        op.create_index(f"ix_{name}_owner_id", name, ["owner_id"])
    op.add_column("documents", sa.Column("is_shared", sa.Boolean(), nullable=False, server_default="false"))


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM users WHERE is_active OR id <> 'admin'")):
        raise RuntimeError("已有账号，禁止直接回退为共享数据库")
    op.drop_column("documents", "is_shared")
    for name in tables:
        op.drop_column(name, "owner_id")
    op.drop_table("auth_sessions")
    op.drop_table("users")

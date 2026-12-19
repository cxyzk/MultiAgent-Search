"""Require a unique normalized email for every account."""
from alembic import op
import sqlalchemy as sa

revision = "b7de8c941ad2"
down_revision = "56ea9431c007"


def upgrade():
    # 旧版空库先创建未启用的管理员，首次设置管理员时 CLI 会替换此占位地址。
    op.execute("""
        UPDATE users SET email = 'bootstrap-admin-' || id || '@example.invalid'
        WHERE email IS NULL AND role = 'admin' AND NOT is_active AND password_hash IS NULL
    """)
    op.execute("""
        UPDATE users SET email = lower(btrim(email))
        WHERE email <> lower(btrim(email))
    """)
    op.alter_column("users", "email", existing_type=sa.String(254), nullable=False)
    op.create_check_constraint(
        "ck_users_email_format", "users",
        "email = lower(email) AND email ~ '^[^[:space:]@]+@[^[:space:]@]+[.][^[:space:]@]+$'",
    )


def downgrade():
    op.drop_constraint("ck_users_email_format", "users", type_="check")
    op.alter_column("users", "email", existing_type=sa.String(254), nullable=True)

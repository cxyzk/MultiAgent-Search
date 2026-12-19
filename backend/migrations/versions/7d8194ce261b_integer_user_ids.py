"""Use PostgreSQL integer for account IDs and their foreign keys."""
from alembic import op
import sqlalchemy as sa

revision = "7d8194ce261b"
down_revision = "b7de8c941ad2"

# Keep the original foreign keys and their delete policies across both directions.
references = (
    ("auth_sessions", "user_id"),
    ("sessions", "owner_id"),
    ("documents", "owner_id"),
    ("llm_calls", "owner_id"),
    ("user_memories", "owner_id"),
)


def change_type(target):
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("LOCK TABLE users, auth_sessions, sessions, documents, llm_calls, user_memories IN ACCESS EXCLUSIVE MODE")
    for table, column in references:
        op.drop_constraint(f"{table}_{column}_fkey", table, type_="foreignkey")
    # PostgreSQL also adjusts the owned identity sequence and checks its range.
    op.alter_column("users", "id", type_=target)
    for table, column in references:
        op.alter_column(table, column, type_=target)
        op.create_foreign_key(
            f"{table}_{column}_fkey", table, "users", [column], ["id"],
            ondelete="CASCADE" if table in ("auth_sessions", "user_memories") else None,
        )


def upgrade():
    change_type(sa.Integer())


def downgrade():
    change_type(sa.BigInteger())

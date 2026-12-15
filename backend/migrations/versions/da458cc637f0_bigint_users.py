"""Replace legacy account keys with PostgreSQL identity values."""
from alembic import op
import sqlalchemy as sa

revision = "da458cc637f0"
down_revision = "7a24bb80ef36"

references = {
    "auth_sessions": "user_id",
    "sessions": "owner_id",
    "documents": "owner_id",
    "llm_calls": "owner_id",
}


def upgrade():
    op.execute("LOCK TABLE users, auth_sessions, sessions, documents, llm_calls IN ACCESS EXCLUSIVE MODE")
    op.add_column("users", sa.Column("new_id", sa.BigInteger(), sa.Identity(), nullable=False))
    for table, column in references.items():
        op.drop_constraint(f"{table}_{column}_fkey", table, type_="foreignkey")
        op.execute(f"UPDATE {table} t SET {column}=u.new_id::text FROM users u WHERE t.{column}=u.id")
        op.alter_column(table, column, type_=sa.BigInteger(), postgresql_using=f"{column}::bigint")
    op.drop_column("users", "id")
    op.alter_column("users", "new_id", new_column_name="id")
    op.create_primary_key("users_pkey", "users", ["id"])
    for table, column in references.items():
        op.create_foreign_key(f"{table}_{column}_fkey", table, "users", [column], ["id"],
                              ondelete="CASCADE" if table == "auth_sessions" else None)


def downgrade():
    raise RuntimeError("Original account IDs require restoring the pre-migration backup.")

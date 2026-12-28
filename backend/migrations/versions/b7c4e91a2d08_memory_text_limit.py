"""Store account memory as text and merge legacy summary chunks."""
import sqlalchemy as sa
from alembic import op

revision = "b7c4e91a2d08"
down_revision = "4a2f6a66cd48"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("user_memories", "value", existing_type=sa.String(512), type_=sa.Text(), existing_nullable=False)
    conn = op.get_bind()
    owners = conn.execute(sa.text(
        "SELECT DISTINCT owner_id FROM user_memories WHERE name LIKE '摘要正文·%'"
    )).scalars().all()
    for owner_id in owners:
        chunks = conn.execute(sa.text(
            "SELECT name, value FROM user_memories "
            "WHERE owner_id = :owner_id AND name LIKE '摘要正文·%' ORDER BY name"
        ), {"owner_id": owner_id}).all()
        text = "".join(row.value for row in chunks)
        conn.execute(sa.text(
            "DELETE FROM user_memories WHERE owner_id = :owner_id AND name LIKE '摘要正文·%'"
        ), {"owner_id": owner_id})
        if text:
            conn.execute(sa.text(
                "INSERT INTO user_memories (owner_id, kind, name, value) "
                "VALUES (:owner_id, '事实', '摘要', :value) "
                "ON CONFLICT (owner_id, kind, name) DO UPDATE SET value = EXCLUDED.value, updated_at = now()"
            ), {"owner_id": owner_id, "value": text})


def downgrade() -> None:
    conn = op.get_bind()
    rows = conn.execute(sa.text(
        "SELECT owner_id, value FROM user_memories WHERE kind = '事实' AND name = '摘要'"
    )).all()
    for row in rows:
        conn.execute(sa.text(
            "DELETE FROM user_memories WHERE owner_id = :owner_id AND kind = '事实' AND name = '摘要'"
        ), {"owner_id": row.owner_id})
        for index in range(0, len(row.value), 500):
            conn.execute(sa.text(
                "INSERT INTO user_memories (owner_id, kind, name, value) "
                "VALUES (:owner_id, '事实', :name, :value)"
            ), {"owner_id": row.owner_id, "name": f"摘要正文·{index // 500 + 1:05}",
                "value": row.value[index:index + 500]})
    op.alter_column("user_memories", "value", existing_type=sa.Text(), type_=sa.String(512), existing_nullable=False)

"""Merge account memory rows into one document."""
import sqlalchemy as sa
from alembic import op

revision = "c8e1a4b70d29"
down_revision = "b7c4e91a2d08"
branch_labels = None
depends_on = None


def _render(rows) -> str:
    chunks = sorted((r for r in rows if r["name"].startswith("摘要正文·")), key=lambda r: r["name"])
    summary = next((r["value"] for r in rows if r["name"] == "摘要"), "")
    parts = [summary or "".join(r["value"] for r in chunks)]
    for kind, title in [("偏好", "交流偏好"), ("事实", "关于你"), ("项目背景", "项目背景")]:
        lines = []
        for row in rows:
            if row["kind"] != kind or row["name"] == "摘要" or row["name"].startswith("摘要正文·"):
                continue
            if row["name"] == "回答语言":
                lines.append(f"请用{row['value']}回答。")
            elif row["name"] in ("你的身份", "助手昵称"):
                lines.append(f"我希望你使用「{row['value']}」这个称呼。")
            else:
                lines.append(f"{row['name']}：{row['value']}")
        if lines:
            parts.append("\n".join([title, *lines]))
    return "\n\n".join(part for part in parts if part)


def upgrade() -> None:
    conn = op.get_bind()
    owners = conn.execute(sa.text("SELECT DISTINCT owner_id FROM user_memories")).scalars().all()
    for owner_id in owners:
        rows = conn.execute(sa.text(
            "SELECT kind, name, value FROM user_memories WHERE owner_id = :owner_id "
            "ORDER BY updated_at DESC, kind, name"
        ), {"owner_id": owner_id}).mappings().all()
        text = _render(rows)
        conn.execute(sa.text("DELETE FROM user_memories WHERE owner_id = :owner_id"), {"owner_id": owner_id})
        if text:
            conn.execute(sa.text(
                "INSERT INTO user_memories (owner_id, kind, name, value) "
                "VALUES (:owner_id, '事实', '摘要', :value)"
            ), {"owner_id": owner_id, "value": text})


def downgrade() -> None:
    pass

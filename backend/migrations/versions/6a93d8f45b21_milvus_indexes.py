"""Track Milvus publication without rewriting existing documents or chunks."""
from alembic import op
import sqlalchemy as sa

revision = "6a93d8f45b21"
down_revision = "7d8194ce261b"


def upgrade():
    op.create_table(
        "document_indexes",
        sa.Column("version", sa.Integer(), sa.Identity(), primary_key=True),
        sa.Column("document_id", sa.String(64), sa.ForeignKey("documents.id", ondelete="CASCADE"),
                  nullable=False, unique=True),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("chunk_count", sa.Integer(), nullable=False),
        sa.Column("vector_count", sa.Integer(), nullable=False),
        sa.Column("vector_model", sa.String(256), nullable=False),
        sa.Column("vector_collection", sa.String(128), nullable=False),
        sa.Column("legacy", sa.Boolean(), nullable=False),
    )


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM document_indexes")):
        raise RuntimeError("请先导出 Milvus 数据并完成回迁")
    op.drop_table("document_indexes")

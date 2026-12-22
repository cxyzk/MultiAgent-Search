"""Retire PostgreSQL chunk storage after the Milvus cutover."""
from alembic import op
import sqlalchemy as sa

revision = "93b876ceda42"
down_revision = "6a93d8f45b21"


def upgrade():
    # Keep the checks and DROP in one transaction, including during offline SQL replay.
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("LOCK TABLE documents, document_indexes, chunks IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM documents d
                WHERE NOT EXISTS (SELECT 1 FROM document_indexes i WHERE i.document_id = d.id)
            ) THEN
                RAISE EXCEPTION '存在未迁移文档，请先使用上一版将文档迁入 Milvus';
            END IF;
            IF EXISTS (SELECT 1 FROM chunks) THEN
                RAISE EXCEPTION 'chunks 表非空，请先备份并核验 Milvus 数据，再清空旧切片。详见 docs/Milvus本地部署与知识库设计.md';
            END IF;
        END $$;
    """)
    op.drop_table("chunks")
    op.drop_column("document_indexes", "legacy")


def downgrade():
    # Only the schema can be restored. Published data remains in Milvus.
    op.add_column("document_indexes", sa.Column("legacy", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.alter_column("document_indexes", "legacy", server_default=None)
    op.create_table(
        "chunks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("document_id", sa.String(64), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("embedding", sa.LargeBinary()),
    )
    op.create_index("idx_chunk_doc", "chunks", ["document_id"])

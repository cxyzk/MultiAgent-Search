"""在测试 schema 的事务内模拟上一版数据库。"""
from importlib import import_module

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.db.session import engine


def check_cutover(conn):
    migration = import_module("migrations.versions.93b876ceda42_milvus_only")
    with Operations.context(MigrationContext.configure(conn)):
        migration.downgrade()
        conn.execute(text("""
            INSERT INTO documents (id, title, owner_id)
            SELECT 'doc', 'test', id FROM users LIMIT 1
        """))
        with pytest.raises(DBAPIError, match="未迁移文档"), conn.begin_nested():
            migration.upgrade()

        conn.execute(text("""
            INSERT INTO document_indexes
                (document_id, state, chunk_count, vector_count, vector_model, vector_collection, legacy)
            VALUES ('doc', 'ready', 1, 0, 'test', 'test', true)
        """))
        conn.execute(text("INSERT INTO chunks (document_id, seq, content) VALUES ('doc', 0, 'original')"))
        with pytest.raises(DBAPIError, match="chunks 表非空"), conn.begin_nested():
            migration.upgrade()
        assert conn.scalar(text("SELECT content FROM chunks")) == "original"

        conn.execute(text("DELETE FROM chunks"))
        migration.upgrade()
        assert conn.scalar(text("SELECT to_regclass('chunks')")) is None
        assert conn.scalar(text("SELECT state FROM document_indexes WHERE document_id = 'doc'")) == "ready"


async def test_milvus_cutover():
    async with engine.connect() as conn:
        await conn.run_sync(check_cutover)
        # Connection close rolls back the test data and DDL.

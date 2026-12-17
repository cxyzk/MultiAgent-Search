"""Convert stored application timestamps to timezone-aware instants."""

import sqlalchemy as sa
from alembic import context, op

revision = "31cad6fe4580"
down_revision = "c2f714a934e8"
branch_labels = None
depends_on = None

CREATED_TABLES = ("sessions", "messages", "tasks", "documents", "llm_calls")
APP_TIMESTAMPS = (
    *((table, "created_at") for table in CREATED_TABLES),
    ("sessions", "updated_at"),
    ("tasks", "finished_at"),
)


def _set_legacy_timezone():
    legacy_timezone = context.get_x_argument(as_dictionary=True).get("legacy_timestamp_timezone")
    if legacy_timezone:
        op.execute(sa.select(sa.func.set_config("TimeZone", legacy_timezone, True)))


def _convert(*, aware: bool):
    _set_legacy_timezone()
    for table, column in APP_TIMESTAMPS:
        op.alter_column(
            table, column, type_=sa.DateTime(timezone=aware),
            postgresql_using=f"{column} AT TIME ZONE current_setting('TimeZone')",
        )
    # The old authentication code stored UTC wall times, independently of the app's local zone.
    op.alter_column(
        "auth_sessions", "expires_at", type_=sa.DateTime(timezone=aware),
        postgresql_using="expires_at AT TIME ZONE 'UTC'",
    )


def upgrade():
    _convert(aware=True)
    for table in CREATED_TABLES:
        op.alter_column(table, "created_at", server_default=sa.func.now())
    op.alter_column("sessions", "updated_at", server_default=sa.func.now())


def downgrade():
    for table in CREATED_TABLES:
        op.alter_column(table, "created_at", server_default=None)
    op.alter_column("sessions", "updated_at", server_default=None)
    _convert(aware=False)

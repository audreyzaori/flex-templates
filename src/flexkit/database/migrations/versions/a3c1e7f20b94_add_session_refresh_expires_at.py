"""add_session_refresh_expires_at

Revision ID: a3c1e7f20b94
Revises: da9166023298
Create Date: 2026-11-27 12:00:00.000000

"""
from datetime import datetime
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'a3c1e7f20b94'
down_revision: Union[str, None] = 'da9166023298'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_sessions = sa.table(
    "user_sessions",
    sa.column("id", sa.Uuid()),
    sa.column("expires_at", sa.DateTime(timezone=True)),
    sa.column("refresh_expires_at", sa.DateTime(timezone=True)),
    sa.column("meta", sa.JSON()),
)


def upgrade() -> None:
    # Batched: SQLite needs copy-table mode for ALTER; passthrough on Postgres/MySQL.
    with op.batch_alter_table("user_sessions") as batch_op:
        batch_op.add_column(
            sa.Column("refresh_expires_at", sa.DateTime(timezone=True), nullable=True)
        )

    # Backfill: meta['refresh_expires_at'] (ISO string written by login) else expires_at.
    bind = op.get_bind()
    rows = bind.execute(sa.select(_sessions.c.id, _sessions.c.expires_at, _sessions.c.meta)).all()
    for row_id, expires_at, meta in rows:
        raw = (meta or {}).get("refresh_expires_at")
        value = datetime.fromisoformat(raw) if raw else expires_at
        bind.execute(
            _sessions.update().where(_sessions.c.id == row_id).values(refresh_expires_at=value)
        )


def downgrade() -> None:
    with op.batch_alter_table("user_sessions") as batch_op:
        batch_op.drop_column("refresh_expires_at")

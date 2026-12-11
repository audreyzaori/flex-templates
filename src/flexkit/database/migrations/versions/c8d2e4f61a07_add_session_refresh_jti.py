"""add_session_refresh_jti

Revision ID: c8d2e4f61a07
Revises: a3c1e7f20b94
Create Date: 2026-12-10 20:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'c8d2e4f61a07'
down_revision: Union[str, None] = 'a3c1e7f20b94'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_sessions = sa.table(
    "user_sessions",
    sa.column("id", sa.Uuid()),
    sa.column("refresh_jti", sa.String()),
    sa.column("meta", sa.JSON()),
)


def upgrade() -> None:
    # Batched: SQLite needs copy-table mode for ALTER; passthrough on Postgres/MySQL.
    with op.batch_alter_table("user_sessions") as batch_op:
        batch_op.add_column(sa.Column("refresh_jti", sa.String(), nullable=True))
        batch_op.create_index("ix_user_sessions_refresh_jti", ["refresh_jti"])

    # Backfill from meta['refresh_jti'] so live sessions keep refreshing after upgrade.
    bind = op.get_bind()
    for row_id, meta in bind.execute(sa.select(_sessions.c.id, _sessions.c.meta)).all():
        jti = (meta or {}).get("refresh_jti")
        if jti:
            bind.execute(
                _sessions.update().where(_sessions.c.id == row_id).values(refresh_jti=jti)
            )


def downgrade() -> None:
    with op.batch_alter_table("user_sessions") as batch_op:
        batch_op.drop_index("ix_user_sessions_refresh_jti")
        batch_op.drop_column("refresh_jti")

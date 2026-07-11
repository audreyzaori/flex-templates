"""add_user_session_meta

Revision ID: da9166023298
Revises: f04265b2ecec
Create Date: 2026-06-09 15:27:06.084817

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'da9166023298'
down_revision: Union[str, None] = 'f04265b2ecec'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("user_sessions", sa.Column("meta", sa.JSON, nullable=True))


def downgrade() -> None:
    op.drop_column("user_sessions", "meta")

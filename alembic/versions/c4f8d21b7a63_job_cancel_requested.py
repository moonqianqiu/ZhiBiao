"""job cancel_requested

Revision ID: c4f8d21b7a63
Revises: 6ab39a52a7a9
Create Date: 2026-12-14

"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = 'c4f8d21b7a63'
down_revision: str | None = '6ab39a52a7a9'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "jobs",
        sa.Column("cancel_requested", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )


def downgrade() -> None:
    op.drop_column("jobs", "cancel_requested")

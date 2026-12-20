"""bidder disabled welfare unit flag

Revision ID: b7e2c9d41a63
Revises: a9f3c1d7e5b2
Create Date: 2026-12-20 20:30:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "b7e2c9d41a63"
down_revision: str | None = "a9f3c1d7e5b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "bidder_profiles",
        sa.Column("disabled_welfare_unit", sa.Text(), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("bidder_profiles", "disabled_welfare_unit")
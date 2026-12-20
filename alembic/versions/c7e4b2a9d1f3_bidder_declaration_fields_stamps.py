"""bidder declaration fields and stamp templates

Revision ID: c7e4b2a9d1f3
Revises: b4d9e2c7a108
Create Date: 2026-12-20 16:00:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "c7e4b2a9d1f3"
down_revision: str | None = "b4d9e2c7a108"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COLUMNS = (
    "employees",
    "annual_revenue",
    "total_assets",
    "industry",
    "product_name",
    "manufacturer",
    "factory_address",
    "component_cost_ratio",
    "key_component",
    "key_process",
    "product_cost_ratio",
)


def upgrade() -> None:
    for name in _COLUMNS:
        op.add_column(
            "bidder_profiles",
            sa.Column(name, sa.Text(), nullable=False, server_default=""),
        )
    op.add_column(
        "bidder_profiles",
        sa.Column(
            "stamps",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
    )


def downgrade() -> None:
    op.drop_column("bidder_profiles", "stamps")
    for name in reversed(_COLUMNS):
        op.drop_column("bidder_profiles", name)
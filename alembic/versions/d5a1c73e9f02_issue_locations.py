"""issues.locations：聚合型规则的位置清单

Revision ID: d5a1c73e9f02
Revises: b31d7c96f2a4
Create Date: 2026-12-14
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "d5a1c73e9f02"
down_revision = "b31d7c96f2a4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("issues", sa.Column("locations", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("issues", "locations")
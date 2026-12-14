"""tenders.deleted_at：回收站软删

Revision ID: b31d7c96f2a4
Revises: c4f8d21b7a63
Create Date: 2026-12-14
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b31d7c96f2a4"
down_revision = "c4f8d21b7a63"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tenders", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_tenders_deleted_at", "tenders", ["deleted_at"])


def downgrade() -> None:
    op.drop_index("ix_tenders_deleted_at", table_name="tenders")
    op.drop_column("tenders", "deleted_at")

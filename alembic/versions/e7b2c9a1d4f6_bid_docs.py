"""bid_docs：既有标书体检结果

Revision ID: e7b2c9a1d4f6
Revises: d5a1c73e9f02
Create Date: 2026-12-15
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "e7b2c9a1d4f6"
down_revision = "d5a1c73e9f02"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "bid_docs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("filename", sa.Text(), nullable=False),
        sa.Column(
            "tender_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenders.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("sections", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("chars", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("stats", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("issues", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_bid_docs_tender_id", "bid_docs", ["tender_id"])


def downgrade() -> None:
    op.drop_index("ix_bid_docs_tender_id", table_name="bid_docs")
    op.drop_table("bid_docs")
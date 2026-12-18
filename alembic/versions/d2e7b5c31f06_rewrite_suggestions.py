"""rewrite suggestions

Revision ID: d2e7b5c31f06
Revises: c1f6a9d40e15
Create Date: 2026-12-18 18:00:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "d2e7b5c31f06"
down_revision: str | None = "c1f6a9d40e15"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "rewrite_suggestions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tender_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("section_id", sa.Integer(), nullable=False),
        sa.Column("section_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("block_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("mode", sa.Text(), nullable=False, server_default="expand"),
        sa.Column("instruction", sa.Text(), nullable=False, server_default=""),
        sa.Column("original_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("proposed_text", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "citations",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "meta",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("status", sa.Text(), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["tender_id"], ["tenders.id"]),
        sa.ForeignKeyConstraint(["section_id"], ["sections.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_rewrite_suggestions_tender_id", "rewrite_suggestions", ["tender_id"], unique=False)
    op.create_index("ix_rewrite_suggestions_section_id", "rewrite_suggestions", ["section_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_rewrite_suggestions_section_id", table_name="rewrite_suggestions")
    op.drop_index("ix_rewrite_suggestions_tender_id", table_name="rewrite_suggestions")
    op.drop_table("rewrite_suggestions")
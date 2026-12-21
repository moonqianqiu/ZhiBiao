"""assist fix proposals

Revision ID: d9e4c2b7f1a3
Revises: b7e2c9d41a63
Create Date: 2026-12-21 14:00:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "d9e4c2b7f1a3"
down_revision: str | None = "b7e2c9d41a63"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    op.create_table(
        "assist_fix_proposals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tender_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "section_id",
            sa.Integer(),
            sa.ForeignKey("sections.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("section_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("section_seq", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("section_title", sa.Text(), nullable=False, server_default=""),
        sa.Column("source_type", sa.Text(), nullable=False, server_default="rule"),
        sa.Column("source_key", sa.Text(), nullable=False, server_default=""),
        sa.Column("rule_id", sa.Text(), nullable=False, server_default=""),
        sa.Column("severity", sa.Text(), nullable=False, server_default="high"),
        sa.Column("category", sa.Text(), nullable=False, server_default=""),
        sa.Column("issue_title", sa.Text(), nullable=False, server_default=""),
        sa.Column("issue_detail", sa.Text(), nullable=False, server_default=""),
        sa.Column("issue_suggestion", sa.Text(), nullable=False, server_default=""),
        sa.Column("quote", sa.Text(), nullable=False, server_default=""),
        sa.Column("action", sa.Text(), nullable=False, server_default="patch"),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("original_body", sa.Text(), nullable=False, server_default=""),
        sa.Column("proposed_body", sa.Text(), nullable=False, server_default=""),
        sa.Column("patches", JSON, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("used_evidence_refs", JSON, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("meta", JSON, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("status", sa.Text(), nullable=False, server_default="pending"),
        sa.Column("before_revision_id", sa.Integer(), nullable=True),
        sa.Column("applied_version", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rolled_back_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_assist_fix_proposals_tender_id", "assist_fix_proposals", ["tender_id"])
    op.create_index("ix_assist_fix_proposals_section_id", "assist_fix_proposals", ["section_id"])
    op.create_index(
        "ix_assist_fix_proposals_tender_created",
        "assist_fix_proposals",
        ["tender_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_assist_fix_proposals_tender_created", table_name="assist_fix_proposals")
    op.drop_index("ix_assist_fix_proposals_section_id", table_name="assist_fix_proposals")
    op.drop_index("ix_assist_fix_proposals_tender_id", table_name="assist_fix_proposals")
    op.drop_table("assist_fix_proposals")
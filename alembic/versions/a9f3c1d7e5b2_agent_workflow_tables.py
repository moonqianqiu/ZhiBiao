"""agent workflow tables

Revision ID: a9f3c1d7e5b2
Revises: c7e4b2a9d1f3
Create Date: 2026-12-20 18:30:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "a9f3c1d7e5b2"
down_revision: str | None = "c7e4b2a9d1f3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    op.create_table(
        "workflow_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tender_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("mode", sa.Text(), nullable=False, server_default="full"),
        sa.Column("status", sa.Text(), nullable=False, server_default="queued"),
        sa.Column("phase", sa.Text(), nullable=False, server_default="preparing"),
        sa.Column("iteration", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_iterations", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("state", JSON, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("budget", JSON, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("usage", JSON, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("pause_reason", sa.Text(), nullable=True),
        sa.Column("paused_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_workflow_runs_tender_id", "workflow_runs", ["tender_id"])
    op.create_index("ix_workflow_runs_tender_created", "workflow_runs", ["tender_id", "created_at"])

    op.create_table(
        "workflow_tasks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workflow_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("task_key", sa.Text(), nullable=False),
        sa.Column("task_type", sa.Text(), nullable=False),
        sa.Column("section_id", sa.Integer(), nullable=True),
        sa.Column("section_seq", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("iteration", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("attempt", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.Text(), nullable=False, server_default="pending"),
        sa.Column("input_brief", JSON, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("result", JSON, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("completion_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("elapsed_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("run_id", "task_key", name="uq_workflow_tasks_key"),
    )
    op.create_index("ix_workflow_tasks_run_id", "workflow_tasks", ["run_id"])

    op.create_table(
        "workflow_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workflow_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("level", sa.Text(), nullable=False, server_default="info"),
        sa.Column("message", sa.Text(), nullable=False, server_default=""),
        sa.Column("payload", JSON, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("run_id", "seq", name="uq_workflow_events_seq"),
    )
    op.create_index("ix_workflow_events_run_id", "workflow_events", ["run_id"])

    op.create_table(
        "workflow_interrupts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workflow_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False, server_default=""),
        sa.Column("message", sa.Text(), nullable=False, server_default=""),
        sa.Column("payload", JSON, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("options", JSON, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("status", sa.Text(), nullable=False, server_default="open"),
        sa.Column("response", JSON, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_workflow_interrupts_run_id", "workflow_interrupts", ["run_id"])
    op.create_index(
        "ix_workflow_interrupts_run_status", "workflow_interrupts", ["run_id", "status"]
    )

    op.create_table(
        "agent_findings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workflow_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "tender_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("section_id", sa.Integer(), nullable=True),
        sa.Column("section_seq", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("fingerprint", sa.Text(), nullable=False),
        sa.Column("severity", sa.Text(), nullable=False, server_default="medium"),
        sa.Column("category", sa.Text(), nullable=False, server_default="其他"),
        sa.Column("quote", sa.Text(), nullable=False, server_default=""),
        sa.Column("issue", sa.Text(), nullable=False, server_default=""),
        sa.Column("suggestion", sa.Text(), nullable=False, server_default=""),
        sa.Column("evidence_refs", JSON, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("source", sa.Text(), nullable=False, server_default="review"),
        sa.Column("auto_fixable", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "requires_user_input", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("status", sa.Text(), nullable=False, server_default="open"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="2"),
        sa.Column("first_seen_iteration", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_seen_iteration", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("resolved_by_task_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("run_id", "fingerprint", name="uq_agent_findings_fp"),
    )
    op.create_index("ix_agent_findings_run_id", "agent_findings", ["run_id"])
    op.create_index("ix_agent_findings_tender_id", "agent_findings", ["tender_id"])
    op.create_index("ix_agent_findings_section_id", "agent_findings", ["section_id"])

    op.create_table(
        "agent_fix_attempts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "finding_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agent_findings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("task_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("section_id", sa.Integer(), nullable=False),
        sa.Column("before_version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("after_version", sa.Integer(), nullable=True),
        sa.Column("before_revision_id", sa.Integer(), nullable=True),
        sa.Column("action", sa.Text(), nullable=False, server_default="patch"),
        sa.Column("diff", JSON, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("used_evidence_refs", JSON, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("status", sa.Text(), nullable=False, server_default="applied"),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_agent_fix_attempts_finding_id", "agent_fix_attempts", ["finding_id"])
    op.create_index("ix_agent_fix_attempts_section_id", "agent_fix_attempts", ["section_id"])

    op.create_table(
        "agent_memory_entries",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workflow_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.Text(), nullable=False, server_default="round_summary"),
        sa.Column("section_id", sa.Integer(), nullable=True),
        sa.Column("finding_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("iteration", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("summary_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("content", JSON, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("token_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_agent_memory_entries_run_id", "agent_memory_entries", ["run_id"])
    op.create_index(
        "ix_agent_memory_run_kind_section",
        "agent_memory_entries",
        ["run_id", "kind", "section_id"],
    )


def downgrade() -> None:
    op.drop_table("agent_memory_entries")
    op.drop_table("agent_fix_attempts")
    op.drop_table("agent_findings")
    op.drop_table("workflow_interrupts")
    op.drop_table("workflow_events")
    op.drop_table("workflow_tasks")
    op.drop_table("workflow_runs")
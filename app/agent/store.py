"""工作流持久化与事件辅助：状态、任务、事件、中断、finding、修复尝试、记忆。"""

from __future__ import annotations

import hashlib
import threading
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.db import SessionLocal
from app.core.models import (
    AgentFinding,
    AgentFixAttempt,
    AgentMemoryEntry,
    Tender,
    WorkflowEvent,
    WorkflowInterrupt,
    WorkflowRun,
    WorkflowTask,
)
from app.services.usage import UsageRecorder

ACTIVE_RUN_STATUSES = ("queued", "running", "awaiting_user", "awaiting_export")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def default_budget(cfg: Settings) -> dict[str, Any]:
    return {
        "max_tokens": int(cfg.agent_max_tokens_per_run),
        "max_wall_seconds": int(cfg.agent_max_wall_seconds),
        "max_llm_calls": int(cfg.agent_max_llm_calls_per_run),
        "context_budget_tokens": int(cfg.agent_context_budget_tokens),
    }


def active_run(session: Session, tender_id: UUID) -> WorkflowRun | None:
    return session.scalar(
        select(WorkflowRun)
        .where(WorkflowRun.tender_id == tender_id, WorkflowRun.status.in_(ACTIVE_RUN_STATUSES))
        .order_by(WorkflowRun.created_at.desc())
        .limit(1)
    )


def latest_run(session: Session, tender_id: UUID) -> WorkflowRun | None:
    return session.scalar(
        select(WorkflowRun)
        .where(WorkflowRun.tender_id == tender_id)
        .order_by(WorkflowRun.created_at.desc())
        .limit(1)
    )


def create_run(
    session: Session,
    tender_id: UUID,
    mode: str,
    created_by: UUID | None,
    cfg: Settings,
    max_iterations: int | None = None,
) -> WorkflowRun:
    run = WorkflowRun(
        tender_id=tender_id,
        mode=mode,
        status="queued",
        phase="preparing",
        iteration=0,
        max_iterations=max(1, int(max_iterations or cfg.agent_max_iterations)),
        state={},
        budget=default_budget(cfg),
        usage={"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "ms": 0},
        summary="已创建自动写标流程，等待开始",
        created_by=created_by,
    )
    session.add(run)
    session.flush()
    return run


def add_event(
    session: Session,
    run_id: UUID,
    event_type: str,
    message: str,
    payload: dict[str, Any] | None = None,
    level: str = "info",
) -> WorkflowEvent:
    seq = int(
        session.scalar(
            select(func.coalesce(func.max(WorkflowEvent.seq), 0)).where(
                WorkflowEvent.run_id == run_id
            )
        )
        or 0
    ) + 1
    event = WorkflowEvent(
        run_id=run_id,
        seq=seq,
        event_type=event_type,
        level=level,
        message=message[:500],
        payload=payload or {},
    )
    session.add(event)
    session.flush()
    return event


def ensure_task(
    session: Session,
    run_id: UUID,
    task_key: str,
    task_type: str,
    *,
    section_id: int | None = None,
    section_seq: int = 0,
    iteration: int = 0,
    attempt: int = 1,
    input_brief: dict[str, Any] | None = None,
) -> tuple[WorkflowTask, bool]:
    existing = session.scalar(
        select(WorkflowTask).where(
            WorkflowTask.run_id == run_id, WorkflowTask.task_key == task_key
        )
    )
    if existing is not None:
        return existing, False
    task = WorkflowTask(
        run_id=run_id,
        task_key=task_key,
        task_type=task_type,
        section_id=section_id,
        section_seq=section_seq,
        iteration=iteration,
        attempt=attempt,
        status="pending",
        input_brief=input_brief or {},
        result={},
    )
    session.add(task)
    session.flush()
    return task, True


def start_task(session: Session, task: WorkflowTask, summary: str = "") -> None:
    task.status = "running"
    task.started_at = utcnow()
    if summary:
        task.summary = summary


def finish_task(
    session: Session,
    task: WorkflowTask,
    status: str,
    *,
    summary: str = "",
    result: dict[str, Any] | None = None,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    elapsed_ms: int = 0,
    error: str | None = None,
) -> None:
    task.status = status
    task.summary = summary[:1000]
    task.result = result or {}
    task.prompt_tokens = int(prompt_tokens or 0)
    task.completion_tokens = int(completion_tokens or 0)
    task.elapsed_ms = int(elapsed_ms or 0)
    task.error = error[:1000] if error else None
    task.finished_at = utcnow()


def open_interrupt(session: Session, run_id: UUID) -> WorkflowInterrupt | None:
    return session.scalar(
        select(WorkflowInterrupt)
        .where(WorkflowInterrupt.run_id == run_id, WorkflowInterrupt.status == "open")
        .order_by(WorkflowInterrupt.created_at.desc())
        .limit(1)
    )


def raise_interrupt(
    session: Session,
    run: WorkflowRun,
    kind: str,
    title: str,
    message: str,
    payload: dict[str, Any] | None = None,
    options: list[dict[str, Any]] | None = None,
) -> WorkflowInterrupt:
    existing = open_interrupt(session, run.id)
    if existing is not None:
        return existing
    run.status = "awaiting_user"
    run.pause_reason = kind
    run.paused_at = utcnow()
    run.summary = title[:500]
    interrupt = WorkflowInterrupt(
        run_id=run.id,
        kind=kind,
        title=title[:200],
        message=message[:1000],
        payload=payload or {},
        options=options
        or [
            {"action": "continue", "label": "处理完成，继续"},
            {"action": "cancel", "label": "停止流程"},
        ],
        status="open",
    )
    session.add(interrupt)
    session.flush()
    add_event(
        session,
        run.id,
        "interrupt_raised",
        title,
        {"kind": kind, "interrupt_id": str(interrupt.id), **(payload or {})},
        level="warn",
    )
    sync_meta(session, run)
    return interrupt


def resolve_interrupt(
    session: Session, interrupt: WorkflowInterrupt, response: dict[str, Any]
) -> None:
    interrupt.status = "resolved"
    interrupt.response = response
    interrupt.resolved_at = utcnow()
    run = session.get(WorkflowRun, interrupt.run_id)
    if run is not None:
        run.status = "queued"
        run.pause_reason = None
        run.paused_at = None
        state = dict(run.state or {})
        state["last_interrupt_response"] = response
        run.state = state
        add_event(
            session,
            run.id,
            "interrupt_resolved",
            f"已处理并继续：{interrupt.title}",
            {"interrupt_id": str(interrupt.id), "response": response},
        )
        sync_meta(session, run)


def add_memory(
    session: Session,
    run_id: UUID,
    kind: str,
    summary_text: str,
    *,
    content: dict[str, Any] | None = None,
    section_id: int | None = None,
    finding_id: UUID | None = None,
    iteration: int = 0,
) -> AgentMemoryEntry:
    text = " ".join((summary_text or "").split())[:600]
    entry = AgentMemoryEntry(
        run_id=run_id,
        kind=kind,
        section_id=section_id,
        finding_id=finding_id,
        iteration=iteration,
        summary_text=text,
        content=content or {},
        token_count=max(1, len(text) // 2),
    )
    session.add(entry)
    session.flush()
    return entry


def finding_fingerprint(
    section_seq: int, category: str, quote: str, issue: str
) -> str:
    def _norm(value: object) -> str:
        return "".join(str(value or "").split()).lower()[:80]

    raw = f"{section_seq}|{category}|{_norm(quote)}|{_norm(issue)}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def finding_counts(session: Session, run_id: UUID) -> dict[str, int]:
    out = {
        "open": 0, "fixing": 0, "fixed_candidate": 0, "verified": 0, "fixed": 0,
        "needs_user": 0, "accepted": 0, "wont_fix": 0, "other": 0,
        "high_open": 0, "medium_open": 0, "low_open": 0,
    }
    rows = session.execute(
        select(AgentFinding.status, AgentFinding.severity, func.count(AgentFinding.id))
        .where(AgentFinding.run_id == run_id)
        .group_by(AgentFinding.status, AgentFinding.severity)
    ).all()
    for status, severity, count in rows:
        n = int(count or 0)
        key = status if status in out else "other"
        out[key] += n
        if status in ("open", "fixing", "fixed_candidate", "needs_user"):
            if severity == "high":
                out["high_open"] += n
            elif severity == "medium":
                out["medium_open"] += n
            else:
                out["low_open"] += n
    out["total"] = sum(v for k, v in out.items() if k not in ("high_open", "medium_open", "low_open"))
    out["blocking"] = out["high_open"] + out["medium_open"]
    return out


def task_counts(session: Session, run_id: UUID) -> dict[str, int]:
    out = {"total": 0, "pending": 0, "running": 0, "done": 0, "failed": 0, "skipped": 0, "needs_user": 0}
    rows = session.execute(
        select(WorkflowTask.status, func.count(WorkflowTask.id))
        .where(WorkflowTask.run_id == run_id)
        .group_by(WorkflowTask.status)
    ).all()
    for status, count in rows:
        n = int(count or 0)
        out["total"] += n
        key = status if status in out else "pending"
        out[key] += n
    return out


def sync_meta(session: Session, run: WorkflowRun) -> None:
    """把运行摘要同步到 tender.meta['workflow']，供列表/总览少查一次。"""
    session.flush()
    tender = session.get(Tender, run.tender_id)
    if tender is None:
        return
    f = finding_counts(session, run.id)
    t = task_counts(session, run.id)
    intr = open_interrupt(session, run.id)
    meta = dict(tender.meta or {})
    meta["workflow"] = {
        "run_id": str(run.id),
        "mode": run.mode,
        "status": run.status,
        "phase": run.phase,
        "iteration": run.iteration,
        "max_iterations": run.max_iterations,
        "summary": run.summary,
        "pause_reason": run.pause_reason,
        "open_findings": f["blocking"],
        "needs_user": f["needs_user"],
        "tasks_total": t["total"],
        "tasks_done": t["done"],
        "interrupt_id": str(intr.id) if intr else None,
        "updated_at": iso(utcnow()),
    }
    tender.meta = meta


def serialize_run(session: Session, run: WorkflowRun, detail: bool = False) -> dict[str, Any]:
    intr = open_interrupt(session, run.id)
    out: dict[str, Any] = {
        "id": str(run.id),
        "tender_id": str(run.tender_id),
        "mode": run.mode,
        "status": run.status,
        "phase": run.phase,
        "iteration": run.iteration,
        "max_iterations": run.max_iterations,
        "summary": run.summary,
        "pause_reason": run.pause_reason,
        "paused_at": iso(run.paused_at),
        "created_at": iso(run.created_at),
        "updated_at": iso(run.updated_at),
        "finished_at": iso(run.finished_at),
        "budget": run.budget or {},
        "usage": run.usage or {},
        "finding_counts": finding_counts(session, run.id),
        "task_counts": task_counts(session, run.id),
        "interrupt": (
            {
                "id": str(intr.id),
                "kind": intr.kind,
                "title": intr.title,
                "message": intr.message,
                "payload": intr.payload or {},
                "options": intr.options or [],
                "created_at": iso(intr.created_at),
            }
            if intr
            else None
        ),
    }
    if detail:
        out["state"] = {
            k: v
            for k, v in (run.state or {}).items()
            if k in ("working_memory", "decisions", "changed_seqs", "write_seqs", "clarify_conflicts", "allow_placeholders")
        }
        tasks = list(
            session.scalars(
                select(WorkflowTask)
                .where(WorkflowTask.run_id == run.id)
                .order_by(WorkflowTask.section_seq, WorkflowTask.created_at)
            )
        )
        out["tasks"] = [
            {
                "id": str(t.id),
                "task_type": t.task_type,
                "section_id": t.section_id,
                "section_seq": t.section_seq,
                "iteration": t.iteration,
                "attempt": t.attempt,
                "status": t.status,
                "summary": t.summary,
                "error": t.error,
                "prompt_tokens": t.prompt_tokens,
                "completion_tokens": t.completion_tokens,
                "elapsed_ms": t.elapsed_ms,
                "created_at": iso(t.created_at),
                "finished_at": iso(t.finished_at),
            }
            for t in tasks
        ]
        events = list(
            session.scalars(
                select(WorkflowEvent)
                .where(WorkflowEvent.run_id == run.id)
                .order_by(WorkflowEvent.seq.desc())
                .limit(40)
            )
        )
        out["events"] = [
            {
                "seq": e.seq,
                "event_type": e.event_type,
                "level": e.level,
                "message": e.message,
                "payload": e.payload or {},
                "created_at": iso(e.created_at),
            }
            for e in reversed(events)
        ]
    return out


class RunUsage:
    """单次 run 的 LLM 用量：写 runs 表，同时把累计值写回 workflow_runs.usage。"""

    def __init__(self, run_id: UUID, tender_id: UUID) -> None:
        self.run_id = run_id
        self.recorder = UsageRecorder(tender_id)
        self._lock = threading.Lock()

    def __call__(
        self,
        stage: str,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        ms: int,
        error: str | None,
    ) -> None:
        self.recorder(stage, model, prompt_tokens, completion_tokens, ms, error)
        with self._lock, SessionLocal() as session, session.begin():
            run = session.get(WorkflowRun, self.run_id)
            if run is not None:
                run.usage = {
                    "calls": int(self.recorder.calls),
                    "prompt_tokens": int(self.recorder.prompt_tokens),
                    "completion_tokens": int(self.recorder.completion_tokens),
                    "ms": int(self.recorder.ms),
                }

    @property
    def calls(self) -> int:
        return int(self.recorder.calls)

    @property
    def total_tokens(self) -> int:
        return int(self.recorder.prompt_tokens + self.recorder.completion_tokens)


__all__ = [
    "AgentFinding",
    "AgentFixAttempt",
    "AgentMemoryEntry",
    "ACTIVE_RUN_STATUSES",
    "RunUsage",
    "WorkflowInterrupt",
    "WorkflowRun",
    "WorkflowTask",
    "active_run",
    "add_event",
    "add_memory",
    "create_run",
    "default_budget",
    "ensure_task",
    "finding_counts",
    "finding_fingerprint",
    "finish_task",
    "iso",
    "latest_run",
    "open_interrupt",
    "raise_interrupt",
    "resolve_interrupt",
    "serialize_run",
    "start_task",
    "sync_meta",
    "task_counts",
    "utcnow",
]
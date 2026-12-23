"""AI 工作流 API：启动/查询/恢复/取消、finding 台账与修复回滚。"""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent import context, fix, review, store
from app.api.deps import get_tender_or_404
from app.api.schemas import JobOut
from app.config import get_settings
from app.core.db import get_session
from app.core.models import (
    AgentFinding,
    AgentFixAttempt,
    Job,
    Section,
    Tender,
    WorkflowEvent,
    WorkflowInterrupt,
    WorkflowRun,
)
from app.llm.client import LLMClient
from app.services import audit, auth as auth_service, jobs
from app.services import tenders as tender_admin

router = APIRouter(prefix="/workflow", tags=["workflow"])


class StartWorkflowIn(BaseModel):
    tender_id: UUID
    mode: str = Field(description="full=全 AI 自动写标；improve=AI 一键处理剩余问题")
    confirm_overwrite: bool = False
    max_iterations: int | None = None


class ResumeIn(BaseModel):
    interrupt_id: UUID | None = None
    action: str = "continue"
    response: dict[str, Any] = Field(default_factory=dict)


class AcceptIn(BaseModel):
    reason: str = ""


_tender_or_404 = get_tender_or_404


def _run_or_404(session: Session, run_id: UUID) -> tuple[WorkflowRun, Tender]:
    run = session.get(WorkflowRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="AI 流程不存在")
    tender = _tender_or_404(session, run.tender_id)
    return run, tender


def _actor_id() -> UUID | None:
    actor = auth_service.current_actor()
    return actor.id if actor and actor.id else None


def _section_titles(session: Session, tender_id: UUID) -> dict[int, str]:
    return {
        row.id: row.title
        for row in session.scalars(select(Section).where(Section.tender_id == tender_id))
    }


def _attempt_out(a: AgentFixAttempt) -> dict[str, Any]:
    return {
        "id": str(a.id),
        "finding_id": str(a.finding_id),
        "task_id": str(a.task_id) if a.task_id else None,
        "section_id": a.section_id,
        "before_version": a.before_version,
        "after_version": a.after_version,
        "before_revision_id": a.before_revision_id,
        "action": a.action,
        "diff": a.diff or {},
        "used_evidence_refs": a.used_evidence_refs or [],
        "status": a.status,
        "reason": a.reason,
        "created_at": store.iso(a.created_at),
    }


def _finding_out(
    f: AgentFinding, titles: dict[int, str], attempts: list[AgentFixAttempt] | None = None
) -> dict[str, Any]:
    return {
        "id": str(f.id),
        "run_id": str(f.run_id),
        "tender_id": str(f.tender_id),
        "section_id": f.section_id,
        "section_seq": f.section_seq,
        "section_title": titles.get(f.section_id, ""),
        "fingerprint": f.fingerprint,
        "severity": f.severity,
        "category": f.category,
        "quote": f.quote,
        "issue": f.issue,
        "suggestion": f.suggestion,
        "evidence_refs": f.evidence_refs or [],
        "source": f.source,
        "rule_id": (re.search(r"R\d{2}", f.category or "") or [None])[0] if (f.source or "") == "rule" else None,
        "auto_fixable": f.auto_fixable,
        "requires_user_input": f.requires_user_input,
        "status": f.status,
        "attempt_count": f.attempts,
        "max_attempts": f.max_attempts,
        "first_seen_iteration": f.first_seen_iteration,
        "last_seen_iteration": f.last_seen_iteration,
        "resolved_by_task_id": str(f.resolved_by_task_id) if f.resolved_by_task_id else None,
        "created_at": store.iso(f.created_at),
        "updated_at": store.iso(f.updated_at),
        "attempts_list": [_attempt_out(a) for a in (attempts or [])],
    }


def _run_detail(session: Session, run: WorkflowRun) -> dict[str, Any]:
    return store.serialize_run(session, run, detail=True)


def _latest_job_for_run(session: Session, tender_id: UUID, run_id: UUID) -> Job | None:
    rows = list(
        session.scalars(
            select(Job)
            .where(Job.tender_id == tender_id, Job.kind == "workflow")
            .order_by(Job.created_at.desc())
            .limit(10)
        )
    )
    for job in rows:
        if str((job.payload or {}).get("run_id") or "") == str(run_id):
            return job
    return None


@router.get("")
def workflow_overview(
    tender_id: UUID = Query(...), session: Session = Depends(get_session)
) -> dict[str, Any]:
    tender = _tender_or_404(session, tender_id)
    active = store.active_run(session, tender.id)
    latest = store.latest_run(session, tender.id) or active
    history_runs = list(
        session.scalars(
            select(WorkflowRun)
            .where(WorkflowRun.tender_id == tender.id)
            .order_by(WorkflowRun.created_at.desc())
            .limit(10)
        )
    )
    latest_detail = _run_detail(session, latest) if latest else None
    active_detail = _run_detail(session, active) if active else None
    meta_workflow = (tender.meta or {}).get("workflow")
    return {
        "tender_id": str(tender.id),
        "active": active_detail,
        "latest": latest_detail,
        "history": [store.serialize_run(session, r, detail=False) for r in history_runs],
        "meta": meta_workflow,
        "finding_counts": store.finding_counts(session, active.id)
        if active is not None
        else (store.finding_counts(session, latest.id) if latest is not None else None),
    }


@router.post("/runs")
def start_workflow(payload: StartWorkflowIn, session: Session = Depends(get_session)) -> dict[str, Any]:
    mode = (payload.mode or "").strip()
    if mode not in ("full", "improve"):
        raise HTTPException(status_code=400, detail="mode 只能是 full（全 AI 自动写标）或 improve（AI 一键处理剩余问题）")
    tender = _tender_or_404(session, payload.tender_id)
    cfg = get_settings()
    if not LLMClient(cfg).available:
        raise HTTPException(status_code=400, detail="LLM 未配置：请先在 .env 中配置模型后再启动 AI 流程")
    active = store.active_run(session, tender.id)
    if active is not None:
        raise HTTPException(status_code=409, detail="该项目已有进行中的 AI 流程，请先查看或取消")
    existing_job = session.scalar(
        select(Job).where(
            Job.tender_id == tender.id,
            Job.status.in_(("pending", "running")),
        )
    )
    if existing_job is not None:
        raise HTTPException(status_code=409, detail="该项目还有普通任务在运行，请等待结束")
    if mode == "improve":
        sections = list(session.scalars(select(Section).where(Section.tender_id == tender.id)))
        if not sections:
            raise HTTPException(status_code=400, detail="当前项目还没有成稿，请先使用全 AI 自动写标或 AI 辅助写标")
    if mode == "full":
        pdf_path = tender_admin.pdf_path_for(tender, cfg)
        if pdf_path is None or not pdf_path.is_file():
            raise HTTPException(status_code=400, detail="找不到上传的招标文件，无法执行全 AI 自动写标")
        sections = list(session.scalars(select(Section).where(Section.tender_id == tender.id)))
        llm_sections = [s for s in sections if (s.strategy or "") == "llm" and (s.body or "").strip()]
        if llm_sections and not payload.confirm_overwrite:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "overwrite_confirm",
                    "message": f"项目已有 {len(llm_sections)} 个模型写作章节，全 AI 自动写标会重写这些章节（旧版本会留快照可回滚），确认继续吗？",
                },
            )
    run = store.create_run(
        session,
        tender.id,
        mode,
        _actor_id(),
        cfg,
        max_iterations=payload.max_iterations,
    )
    store.add_event(
        session,
        run.id,
        "run_queued",
        "已创建全 AI 自动写标流程" if mode == "full" else "已创建 AI 一键处理剩余问题流程",
        {"mode": mode},
    )
    store.sync_meta(session, run)
    job = jobs.enqueue(session, tender.id, "workflow", {"run_id": str(run.id), "mode": mode})
    audit.record(
        session,
        "workflow.start",
        object_type="workflow_run",
        object_id=run.id,
        tender_id=tender.id,
        detail={"mode": mode, "job_id": str(job.id)},
    )
    session.commit()
    return {"run": _run_detail(session, run), "job": JobOut.model_validate(job).model_dump()}


@router.get("/runs/{run_id}")
def get_run(run_id: UUID, session: Session = Depends(get_session)) -> dict[str, Any]:
    run, _ = _run_or_404(session, run_id)
    return {"run": _run_detail(session, run)}


@router.get("/runs/{run_id}/events")
def get_run_events(
    run_id: UUID,
    after_seq: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=500),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    run, _ = _run_or_404(session, run_id)
    events = list(
        session.scalars(
            select(WorkflowEvent)
            .where(WorkflowEvent.run_id == run.id, WorkflowEvent.seq > after_seq)
            .order_by(WorkflowEvent.seq.asc())
            .limit(limit)
        )
    )
    return {
        "run_id": str(run.id),
        "status": run.status,
        "phase": run.phase,
        "events": [
            {
                "seq": e.seq,
                "event_type": e.event_type,
                "level": e.level,
                "message": e.message,
                "payload": e.payload or {},
                "created_at": store.iso(e.created_at),
            }
            for e in events
        ],
    }


@router.get("/runs/{run_id}/findings")
def get_run_findings(
    run_id: UUID,
    status: str | None = Query(None),
    severity: str | None = Query(None),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    run, tender = _run_or_404(session, run_id)
    titles = _section_titles(session, tender.id)
    stmt = select(AgentFinding).where(AgentFinding.run_id == run.id)
    if status:
        stmt = stmt.where(AgentFinding.status == status)
    if severity:
        stmt = stmt.where(AgentFinding.severity == severity)
    findings = list(session.scalars(stmt.order_by(AgentFinding.section_seq, AgentFinding.created_at)))
    attempts = list(
        session.scalars(
            select(AgentFixAttempt)
            .where(AgentFixAttempt.finding_id.in_([f.id for f in findings]))
            .order_by(AgentFixAttempt.created_at.asc())
        )
    ) if findings else []
    by_finding: dict[UUID, list[AgentFixAttempt]] = {}
    for a in attempts:
        by_finding.setdefault(a.finding_id, []).append(a)
    return {
        "run_id": str(run.id),
        "counts": store.finding_counts(session, run.id),
        "findings": [
            _finding_out(f, titles, by_finding.get(f.id, []))
            for f in findings
        ],
    }


@router.get("/findings/{finding_id}/attempts")
def get_finding_attempts(finding_id: UUID, session: Session = Depends(get_session)) -> dict[str, Any]:
    finding = session.get(AgentFinding, finding_id)
    if finding is None:
        raise HTTPException(status_code=404, detail="审查问题不存在")
    _tender_or_404(session, finding.tender_id)
    attempts = list(
        session.scalars(
            select(AgentFixAttempt)
            .where(AgentFixAttempt.finding_id == finding.id)
            .order_by(AgentFixAttempt.created_at.asc())
        )
    )
    return {"finding_id": str(finding.id), "attempts": [_attempt_out(a) for a in attempts]}


@router.get("/runs/{run_id}/history/search")
def search_run_history(
    run_id: UUID,
    q: str = Query(""),
    section_id: int | None = Query(None),
    finding_id: UUID | None = Query(None),
    kind: str | None = Query(None),
    limit: int = Query(10, ge=1, le=50),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    run, _ = _run_or_404(session, run_id)
    items = context.search_history(
        session,
        run.id,
        query=q,
        section_id=section_id,
        finding_id=finding_id,
        kind=kind,
        limit=limit,
    )
    return {"run_id": str(run.id), "items": items}


@router.post("/runs/{run_id}/resume")
def resume_workflow(
    run_id: UUID, payload: ResumeIn, session: Session = Depends(get_session)
) -> dict[str, Any]:
    run, tender = _run_or_404(session, run_id)
    if run.status not in ("awaiting_user", "queued"):
        raise HTTPException(status_code=409, detail="当前流程不在等待人工处理状态")
    interrupt = None
    if payload.interrupt_id:
        interrupt = session.get(WorkflowInterrupt, payload.interrupt_id)
        if interrupt is None or interrupt.run_id != run.id:
            raise HTTPException(status_code=404, detail="中断记录不存在")
    else:
        interrupt = store.open_interrupt(session, run.id)
    if interrupt is None or interrupt.status != "open":
        raise HTTPException(status_code=409, detail="当前没有待处理的中断")

    action = (payload.action or "continue").strip()
    cfg = get_settings()
    response = {**payload.response, "action": action}
    if action == "cancel":
        store.resolve_interrupt(session, interrupt, response)
        run.status = "cancelled"
        run.pause_reason = None
        run.paused_at = None
        run.finished_at = store.utcnow()
        run.summary = "已取消 AI 流程，当前稿件保留"
        store.add_event(session, run.id, "run_cancelled", "用户取消了 AI 流程", {"interrupt_id": str(interrupt.id)}, level="warn")
        store.sync_meta(session, run)
        audit.record(session, "workflow.cancel", object_type="workflow_run", object_id=run.id, tender_id=tender.id)
        session.commit()
        return {"run": _run_detail(session, run)}

    state = dict(run.state or {})
    if interrupt.kind == "budget_exceeded":
        budget = dict(run.budget or {})
        budget["max_tokens"] = int(budget.get("max_tokens") or cfg.agent_max_tokens_per_run) + int(cfg.agent_max_tokens_per_run)
        budget["max_llm_calls"] = int(budget.get("max_llm_calls") or cfg.agent_max_llm_calls_per_run) + int(cfg.agent_max_llm_calls_per_run)
        budget["max_wall_seconds"] = int(budget.get("max_wall_seconds") or cfg.agent_max_wall_seconds) + int(cfg.agent_max_wall_seconds)
        run.budget = budget
        state["active_wall_seconds"] = 0
    elif interrupt.kind == "max_iterations":
        run.max_iterations = int(run.max_iterations or cfg.agent_max_iterations) + max(1, int(cfg.agent_max_iterations))
        state["no_progress_rounds"] = 0
    elif interrupt.kind == "no_progress":
        findings = list(
            session.scalars(
                select(AgentFinding).where(
                    AgentFinding.run_id == run.id,
                    AgentFinding.status.in_(("open", "fixing")),
                )
            )
        )
        for f in findings:
            if f.auto_fixable:
                f.status = "accepted"
                f.requires_user_input = False
                store.add_memory(
                    session,
                    run.id,
                    "decision_note",
                    f"用户忽略未收敛问题：第 {f.section_seq} 章 {f.issue[:100]}",
                    section_id=f.section_id,
                    finding_id=f.id,
                    iteration=run.iteration,
                )
                review.sync_ai_review(session, run.id, tender.id)
    elif interrupt.kind == "finding_needs_user":
        if interrupt.payload and interrupt.payload.get("reason") != "stale_version":
            blocking = list(
                session.scalars(
                    select(AgentFinding).where(
                        AgentFinding.run_id == run.id,
                        AgentFinding.status == "needs_user",
                        AgentFinding.severity.in_(("high", "medium")),
                    )
                )
            )
            if blocking:
                raise HTTPException(
                    status_code=409,
                    detail=f"仍有 {len(blocking)} 条中/高风险问题待人工处理：请逐条「接受不改」或手动修改后再继续",
                )
    elif interrupt.kind == "rule_blockers":
        state["allow_rule_blockers"] = True
    elif interrupt.kind == "bidder_checklist":
        # 用户已知悉资料缺口并选择按现有资料继续；不再重复前置暂停，也不放开占位符兜底
        state["bidder_checklist_ack"] = True
    elif interrupt.kind == "missing_bidder_info":
        state["allow_placeholders"] = True
        state["allow_missing_bidder"] = True
    if interrupt.kind in ("max_iterations", "finding_needs_user", "no_progress"):
        # 中断恢复不要重跑刚结束的审查阶段；有可自动修项就进入修复，否则直接定稿
        has_open_fixable = session.scalar(
            select(AgentFinding.id)
            .where(
                AgentFinding.run_id == run.id,
                AgentFinding.status.in_(("open", "fixing")),
                AgentFinding.auto_fixable.is_(True),
            )
            .limit(1)
        )
        run.phase = "fixing" if has_open_fixable else "finalizing"
        state["current_phase"] = run.phase
        state["changed_seqs"] = []
    run.state = state
    store.resolve_interrupt(session, interrupt, response)
    run.status = "queued"
    job = jobs.enqueue(session, tender.id, "workflow", {"run_id": str(run.id), "mode": run.mode, "resume": True})
    audit.record(
        session,
        "workflow.resume",
        object_type="workflow_run",
        object_id=run.id,
        tender_id=tender.id,
        detail={"kind": interrupt.kind, "action": action, "job_id": str(job.id)},
    )
    session.commit()
    return {"run": _run_detail(session, run), "job": JobOut.model_validate(job).model_dump()}


@router.post("/runs/{run_id}/cancel")
def cancel_workflow(run_id: UUID, session: Session = Depends(get_session)) -> dict[str, Any]:
    run, tender = _run_or_404(session, run_id)
    if run.status in ("awaiting_user", "queued"):
        interrupt = store.open_interrupt(session, run.id)
        if interrupt is not None:
            store.resolve_interrupt(session, interrupt, {"action": "cancel", "by": "cancel_endpoint"})
        run.status = "cancelled"
        run.pause_reason = None
        run.paused_at = None
        run.finished_at = store.utcnow()
        run.summary = "已取消 AI 流程，当前稿件保留"
        store.add_event(session, run.id, "run_cancelled", "用户取消了 AI 流程", level="warn")
        store.sync_meta(session, run)
        session.commit()
        return {"run": _run_detail(session, run)}
    if run.status in ("awaiting_export", "failed", "cancelled"):
        raise HTTPException(status_code=409, detail="流程已结束，无需取消")
    job = _latest_job_for_run(session, tender.id, run.id)
    if job is None or job.status not in ("pending", "running"):
        raise HTTPException(status_code=409, detail="找不到正在运行的任务")
    jobs.request_cancel(session, job.id)
    if job.status == "cancelled":
        run.status = "cancelled"
        run.pause_reason = None
        run.paused_at = None
        run.finished_at = store.utcnow()
        run.summary = "已取消 AI 流程，当前稿件保留"
        store.add_event(session, run.id, "run_cancelled", "用户取消了 AI 流程", level="warn")
        store.sync_meta(session, run)
    else:
        store.add_event(session, run.id, "cancel_requested", "已请求取消，等待当前步骤结束", level="warn")
    audit.record(session, "workflow.cancel", object_type="workflow_run", object_id=run.id, tender_id=tender.id)
    session.commit()
    return {"run": _run_detail(session, run)}


@router.post("/findings/{finding_id}/accept")
def accept_finding(
    finding_id: UUID, payload: AcceptIn, session: Session = Depends(get_session)
) -> dict[str, Any]:
    finding = session.get(AgentFinding, finding_id)
    if finding is None:
        raise HTTPException(status_code=404, detail="审查问题不存在")
    tender = _tender_or_404(session, finding.tender_id)
    if finding.status in ("verified", "fixed", "wont_fix"):
        raise HTTPException(status_code=409, detail="这条问题已经关闭，无需接受")
    if finding.status == "accepted":
        titles = _section_titles(session, tender.id)
        return {"finding": _finding_out(finding, titles)}
    run = session.get(WorkflowRun, finding.run_id)
    finding.status = "accepted"
    finding.requires_user_input = False
    run_id = finding.run_id
    titles = _section_titles(session, tender.id)
    store.add_memory(
        session,
        run_id,
        "decision_note",
        f"用户接受不改：第 {finding.section_seq} 章 {finding.issue[:100]}"
        + (f"（理由：{payload.reason[:160]}）" if payload.reason else ""),
        section_id=finding.section_id,
        finding_id=finding.id,
        iteration=run.iteration if run else 0,
        content={"reason": payload.reason, "issue": finding.issue},
    )
    if run is not None:
        store.add_event(
            session,
            run.id,
            "finding_accepted",
            f"已接受不改：第 {finding.section_seq} 章「{finding.issue[:80]}」",
            {"finding_id": str(finding.id), "reason": payload.reason},
        )
        review.sync_ai_review(session, run.id, tender.id)
        store.sync_meta(session, run)
    session.commit()
    return {"finding": _finding_out(finding, titles)}


@router.post("/findings/{finding_id}/retry")
def retry_finding(finding_id: UUID, session: Session = Depends(get_session)) -> dict[str, Any]:
    finding = session.get(AgentFinding, finding_id)
    if finding is None:
        raise HTTPException(status_code=404, detail="审查问题不存在")
    tender = _tender_or_404(session, finding.tender_id)
    run = session.get(WorkflowRun, finding.run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="AI 流程不存在")
    if run.status in ("queued", "running"):
        raise HTTPException(status_code=409, detail="流程正在运行，请等待当前步骤结束")
    open_intr = store.open_interrupt(session, run.id)
    if open_intr is not None:
        raise HTTPException(status_code=409, detail="请先处理当前中断再重试")
    if not finding.auto_fixable:
        raise HTTPException(status_code=400, detail="这条问题不在自动修复策略范围内，请手动修改正文")
    finding.status = "open"
    finding.attempts = 0
    finding.requires_user_input = False
    titles = _section_titles(session, tender.id)
    job = None
    if run.status in ("awaiting_export", "failed"):
        run.status = "queued"
        run.phase = "fixing"
        run.finished_at = None
        run.pause_reason = None
        run.summary = "重新尝试修复未解决的审查问题"
        state = dict(run.state or {})
        state["current_phase"] = "fixing"
        state["no_progress_rounds"] = 0
        state.setdefault("changed_seqs", [])
        run.state = state
        store.add_event(
            session,
            run.id,
            "finding_retry",
            f"重新尝试修复：第 {finding.section_seq} 章「{finding.issue[:80]}」",
            {"finding_id": str(finding.id)},
        )
        store.sync_meta(session, run)
        job = jobs.enqueue(session, tender.id, "workflow", {"run_id": str(run.id), "mode": run.mode, "retry": True})
    else:
        store.add_event(
            session,
            run.id,
            "finding_retry",
            f"已把问题重新标记为待修复：第 {finding.section_seq} 章「{finding.issue[:80]}」",
            {"finding_id": str(finding.id)},
        )
        store.sync_meta(session, run)
    review.sync_ai_review(session, run.id, tender.id)
    session.commit()
    out: dict[str, Any] = {"finding": _finding_out(finding, titles), "run": _run_detail(session, run)}
    if job is not None:
        out["job"] = JobOut.model_validate(job).model_dump()
    return out


@router.post("/fix-attempts/{attempt_id}/rollback")
def rollback_fix_attempt(attempt_id: UUID, session: Session = Depends(get_session)) -> dict[str, Any]:
    attempt = session.get(AgentFixAttempt, attempt_id)
    if attempt is None:
        raise HTTPException(status_code=404, detail="修复记录不存在")
    finding = session.get(AgentFinding, attempt.finding_id)
    if finding is None:
        raise HTTPException(status_code=404, detail="修复记录不存在")
    tender = _tender_or_404(session, finding.tender_id)
    run = session.get(WorkflowRun, finding.run_id)
    if run is not None and run.status in ("queued", "running"):
        raise HTTPException(status_code=409, detail="流程正在运行，请等待当前步骤结束再回滚")
    try:
        fix.rollback_attempt(tender.id, attempt_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    session.expire_all()
    attempt = session.get(AgentFixAttempt, attempt_id)
    finding = session.get(AgentFinding, attempt.finding_id) if attempt else None
    titles = _section_titles(session, tender.id)
    assert finding is not None and attempt is not None
    return {"attempt": _attempt_out(attempt), "finding": _finding_out(finding, titles)}
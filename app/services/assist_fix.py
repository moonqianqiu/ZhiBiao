"""检查结果 AI 辅助修复：生成补丁预览、确认应用、自动重检与回滚。"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select

from app.agent import context, fix
from app.agent.rule_findings import classify_rule_issue
from app.config import Settings, get_settings
from app.core.db import SessionLocal
from app.core.models import (
    AssistFixProposal,
    BidderProfile,
    Issue,
    Section,
    Tender,
    WorkflowRun,
)
from app.generation.blocks import split_paragraphs
from app.llm.client import LLMClient
from app.services import pipeline


class AssistFixError(RuntimeError):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def serialize_proposal(p: AssistFixProposal) -> dict[str, Any]:
    return {
        "id": str(p.id),
        "tender_id": str(p.tender_id),
        "section_id": p.section_id,
        "section_seq": p.section_seq,
        "section_title": p.section_title,
        "section_version": p.section_version,
        "source_type": p.source_type,
        "source_key": p.source_key,
        "rule_id": p.rule_id,
        "severity": p.severity,
        "category": p.category,
        "issue_title": p.issue_title,
        "issue_detail": p.issue_detail,
        "issue_suggestion": p.issue_suggestion,
        "quote": p.quote,
        "action": p.action,
        "summary": p.summary,
        "before_body": p.original_body,
        "proposed_body": p.proposed_body,
        "patches": p.patches or [],
        "status": p.status,
        "before_revision_id": p.before_revision_id,
        "applied_version": p.applied_version,
        "created_at": p.created_at.isoformat() if p.created_at else None,
        "applied_at": p.applied_at.isoformat() if p.applied_at else None,
        "rolled_back_at": p.rolled_back_at.isoformat() if p.rolled_back_at else None,
    }


def _match_review_finding(review: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any] | None:
    findings = review.get("findings") if isinstance(review.get("findings"), list) else []
    fid = str(payload.get("finding_id") or "").strip()
    if fid:
        for f in findings:
            if str(f.get("finding_id") or "") == fid:
                return f
    seq = payload.get("section_seq")
    quote = str(payload.get("quote") or "")
    issue = str(payload.get("issue") or "")
    for f in findings:
        if seq is not None and int(f.get("section_seq") or 0) != int(seq):
            continue
        if quote and str(f.get("quote") or "") != quote:
            continue
        if issue and str(f.get("issue") or "") != issue:
            continue
        return f
    return None


def _decision_text(tender_id: UUID) -> str:
    with SessionLocal() as session:
        run = session.scalar(
            select(WorkflowRun)
            .where(WorkflowRun.tender_id == tender_id)
            .order_by(WorkflowRun.created_at.desc())
            .limit(1)
        )
        state = dict(run.state or {}) if run is not None else {}
        decisions = list(state.get("decisions") or [])
        conflicts = list(state.get("clarify_conflicts") or [])
    return context.decision_block(decisions, conflicts)


def _bidder_text(tender_id: UUID) -> str:
    with SessionLocal() as session:
        from app.services import bidder_profiles

        bidder = bidder_profiles.profile_for_tender(session, tender_id)
        return context.bidder_block(bidder)


def propose_assist_fix(
    tender_id: UUID,
    payload: dict[str, Any],
    cfg: Settings | None = None,
) -> dict[str, Any]:
    cfg = cfg or get_settings()
    started = time.perf_counter()
    source_type = str(payload.get("source_type") or "").strip()
    if source_type not in ("rule", "review"):
        raise AssistFixError("source_type 只能是 rule 或 review")

    with SessionLocal() as session:
        tender = session.get(Tender, tender_id)
        if tender is None or tender.deleted_at is not None:
            raise AssistFixError("项目不存在", 404)
        if source_type == "rule":
            rule_id = str(payload.get("rule_id") or "").strip().upper()
            if not rule_id:
                raise AssistFixError("缺少 rule_id")
            issue = session.scalar(
                select(Issue)
                .where(
                    Issue.tender_id == tender_id,
                    Issue.rule_id == rule_id,
                    Issue.state == "must_fix",
                )
                .order_by(Issue.id.desc())
                .limit(1)
            )
            if issue is None:
                raise AssistFixError(f"规则 {rule_id} 当前不是必须修项，可能已经被修复或重检状态已变化", 409)
            cls = classify_rule_issue(session, tender_id, issue)
            section: Section | None = cls["section"]
            if not cls["auto_fixable"] or section is None:
                raise AssistFixError(str(cls["suggestion"] or "这条规则问题不适合 AI 自动修改，请按建议人工处理"), 409)
            source_key = f"rule:{rule_id}"
            category = str(cls["category"])
            severity = "high"
            issue_title = f"{rule_id} · {(issue.message or '规则检查未通过')[:70]}"
            issue_detail = issue.message or ""
            issue_suggestion = str(issue.suggestion or cls["suggestion"] or "")
            quote = issue.quote or ""
            rule_id_value = rule_id
        else:
            review = (tender.meta or {}).get("ai_review")
            if not isinstance(review, dict) or not review.get("findings"):
                raise AssistFixError("当前没有可修复的 AI 审查结果，请先运行独立审查", 409)
            if review.get("stale"):
                raise AssistFixError("AI 审查结果已过期（正文在审查后有改动），请先重新审查再修复", 409)
            finding = _match_review_finding(review, payload)
            if finding is None:
                raise AssistFixError("没有找到这条 AI 审查问题，可能已更新，请刷新页面", 404)
            seq = int(finding.get("section_seq") or 0)
            section = session.scalar(
                select(Section).where(Section.tender_id == tender_id, Section.seq == seq)
            )
            if section is None or (section.strategy or "") != "llm" or not (section.body or "").strip():
                raise AssistFixError("这条审查问题所在章节不是模型生成正文，无法自动改写", 409)
            source_key = str(finding.get("finding_id") or f"review:{seq}")
            category = str(finding.get("category") or "审查建议")
            severity = str(finding.get("severity") or "medium")
            issue_title = str(finding.get("issue") or "AI 审查问题")[:70]
            issue_detail = str(finding.get("issue") or "")
            issue_suggestion = str(finding.get("suggestion") or "")
            quote = str(finding.get("quote") or "")
            rule_id_value = ""
        if (section.strategy or "") != "llm":
            raise AssistFixError("该问题位于模板/固定格式章节，AI 只修改模型生成的章节，请手动处理", 409)
        current_body = section.body or ""
        if not current_body.strip() and rule_id_value != "R02":
            raise AssistFixError("目标章节当前为空，无法基于现有正文生成补丁", 409)
        section_id = section.id
        section_seq = section.seq
        section_title = section.title or ""
        before_version = section.version
        target_words = section.target_words or 800

    extract = pipeline.read_artifact(tender_id, "extract") or {}
    outline = pipeline.read_artifact(tender_id, "outline") or {}
    if not extract or not outline:
        raise AssistFixError("缺少抽取或大纲产物，无法生成修复建议", 409)
    llm = LLMClient(cfg)
    if not llm.available:
        raise AssistFixError("LLM 未配置：请检查 .env 的 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL", 503)
    bidder_text = _bidder_text(tender_id)
    decision_text = _decision_text(tender_id)
    finding_payload = [
        {
            "id": source_key,
            "severity": severity,
            "category": category,
            "quote": quote,
            "issue": issue_detail,
            "suggestion": issue_suggestion,
        }
    ]
    raw = fix._run_fix_llm(
        cfg,
        None,
        llm,
        extract=extract,
        outline=outline,
        section_seq=section_seq,
        section_title=section_title,
        current_body=current_body,
        finding_payload=finding_payload,
        bidder_text=bidder_text,
        decision_text=decision_text,
        prior="",
        tender_id=tender_id,
    )
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    action = str(raw.get("action") or "").strip()
    summary = str(raw.get("summary") or "").strip()[:400]
    if action == "cannot_fix":
        reason = summary or str(raw.get("reason_code") or "AI 判断这条问题不适合自动文本修复")
        raise AssistFixError(f"AI 判断无法自动修复：{reason}。请按建议人工处理。", 422)
    evidence_text = fix._evidence_text(current_body, extract, bidder_text, decision_text)
    rejection, new_body, applied_patches = fix._build_candidate(
        action or "patch", raw, current_body, evidence_text, cfg, target_words
    )
    if rejection is not None:
        raise AssistFixError(f"AI 返回的修改未通过校验：{rejection}，请重试或人工处理", 422)
    if not applied_patches:
        applied_patches = [{"old_text": current_body, "new_text": new_body}]

    with SessionLocal() as session, session.begin():
        p = AssistFixProposal(
            tender_id=tender_id,
            section_id=section_id,
            section_version=before_version,
            section_seq=section_seq,
            section_title=section_title,
            source_type=source_type,
            source_key=source_key,
            rule_id=rule_id_value,
            severity=severity,
            category=category,
            issue_title=issue_title,
            issue_detail=issue_detail,
            issue_suggestion=issue_suggestion,
            quote=quote,
            action=action or "patch",
            summary=summary or "AI 辅助修复建议",
            original_body=current_body,
            proposed_body=new_body,
            patches=applied_patches,
            used_evidence_refs=raw.get("used_evidence_refs") if isinstance(raw.get("used_evidence_refs"), list) else [],
            meta={"elapsed_ms": elapsed_ms, "target_words": target_words},
            status="pending",
        )
        session.add(p)
        session.flush()
        return serialize_proposal(p)


def apply_proposal(tender_id: UUID, proposal_id: UUID) -> dict[str, Any]:
    with SessionLocal() as session:
        p = session.get(AssistFixProposal, proposal_id)
        if p is None or p.tender_id != tender_id:
            raise AssistFixError("修复建议不存在", 404)
        if p.status != "pending":
            raise AssistFixError("这条修复建议已处理，请重新生成", 409)
        section_id = p.section_id
        expected_version = p.section_version
        proposed_body = p.proposed_body or ""
        if not proposed_body.strip():
            raise AssistFixError("修复结果为空，无法应用", 422)
    extract = pipeline.read_artifact(tender_id, "extract") or {}
    outline = pipeline.read_artifact(tender_id, "outline") or {}
    if not extract or not outline:
        raise AssistFixError("缺少抽取或大纲产物，无法应用修复", 409)
    with SessionLocal() as session, session.begin():
        p = session.get(AssistFixProposal, proposal_id)
        if p is None or p.tender_id != tender_id or p.status != "pending":
            raise AssistFixError("这条修复建议已处理，请刷新页面", 409)
        row = session.get(Section, section_id)
        if row is None or row.tender_id != tender_id:
            raise AssistFixError("章节不存在", 404)
        if row.version != expected_version:
            raise AssistFixError(
                f"第 {row.seq} 章已被修改（当前 v{row.version}，建议基于 v{expected_version}），请重新生成 AI 修复",
                409,
            )
        before_revision_id = pipeline._snapshot(session, row, "assist_fix")
        row.blocks = split_paragraphs(proposed_body)
        row.body = proposed_body
        row.word_count = len(proposed_body)
        row.blocking_issues = []
        row.version += 1
        session.flush()
        gen = pipeline._gen_from_session(session, tender_id)
        pipeline._save(tender_id, "gen", gen)
        pipeline._refresh_checks(
            session,
            tender_id,
            extract,
            outline,
            gen,
            content_changed=True,
            mark_ai_review_stale=True,
        )
        p.status = "applied"
        p.before_revision_id = before_revision_id
        p.applied_version = row.version
        p.applied_at = datetime.now(timezone.utc)
        session.flush()
        return serialize_proposal(p)


def discard_proposal(tender_id: UUID, proposal_id: UUID) -> dict[str, Any]:
    with SessionLocal() as session, session.begin():
        p = session.get(AssistFixProposal, proposal_id)
        if p is None or p.tender_id != tender_id:
            raise AssistFixError("修复建议不存在", 404)
        if p.status == "pending":
            p.status = "discarded"
        session.flush()
        return serialize_proposal(p)


def rollback_proposal(tender_id: UUID, proposal_id: UUID) -> dict[str, Any]:
    with SessionLocal() as session:
        p = session.get(AssistFixProposal, proposal_id)
        if p is None or p.tender_id != tender_id:
            raise AssistFixError("修复建议不存在", 404)
        if p.status != "applied" or not p.before_revision_id:
            raise AssistFixError("这次 AI 修复当前不可回滚", 409)
        section_id = p.section_id
        revision_id = p.before_revision_id
    restored = pipeline.restore_revision(tender_id, section_id, revision_id)
    with SessionLocal() as session, session.begin():
        p = session.get(AssistFixProposal, proposal_id)
        if p is not None:
            p.status = "rolled_back"
            p.rolled_back_at = datetime.now(timezone.utc)
        session.flush()
        out = serialize_proposal(p) if p is not None else {}
    out["restored_section"] = restored
    return out


def list_proposals(tender_id: UUID, limit: int = 10) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        rows = list(
            session.scalars(
                select(AssistFixProposal)
                .where(AssistFixProposal.tender_id == tender_id)
                .order_by(AssistFixProposal.created_at.desc())
                .limit(max(1, min(limit, 50)))
            )
        )
        return [serialize_proposal(p) for p in rows]
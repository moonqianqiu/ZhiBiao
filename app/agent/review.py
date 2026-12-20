"""独立审查子 Agent（工作流版）：干净上下文、结构化 findings、跨轮去重与状态流转。"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent import store
from app.agent.context import decision_block, review_context_block
from app.config import Settings
from app.core.db import SessionLocal
from app.core.models import AgentFinding, AgentFixAttempt, Section, Tender
from app.llm.client import LLMClient, LLMUnavailable
from app.review.reviewer import make_batches, normalize_findings

log = logging.getLogger("zhibiao.agent.review")
PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "review.md"
LOCAL_TZ = ZoneInfo("Asia/Shanghai")

PROHIBITED_AUTOFIX_TERMS = (
    "资质",
    "证书",
    "业绩",
    "人员",
    "项目经理",
    "团队",
    "报价",
    "金额",
    "价格",
    "财务",
    "营收",
    "资产",
    "承诺",
    "法定",
    "签章",
    "盖章",
    "签字",
    "授权",
    "声明",
    "营业执照",
    "信用",
    "社保",
    "纳税",
    "有效期",
    "证书编号",
    "合同金额",
)


def auto_fixable_policy(section: Section, item: dict[str, Any]) -> bool:
    if (section.strategy or "") != "llm":
        return False
    # 低优先级建议默认保留不改，避免在主观小问题上反复消耗轮次
    if str(item.get("severity") or "") not in ("high", "medium"):
        return False
    text = " ".join(
        str(item.get(k) or "") for k in ("category", "quote", "issue", "suggestion")
    )
    if any(term in text for term in PROHIBITED_AUTOFIX_TERMS):
        return False
    return True


def _now_label() -> str:
    return datetime.now(LOCAL_TZ).strftime("%Y-%m-%d %H:%M")


def _review_llm(cfg: Settings, usage: Any) -> tuple[LLMClient, str]:
    review_cfg = cfg
    if cfg.review_model.strip():
        review_cfg = cfg.model_copy(update={"llm_model": cfg.review_model.strip()})
    llm = LLMClient(review_cfg, on_usage=usage)
    llm.stage = "workflow:review"
    return llm, review_cfg.llm_model


def sync_ai_review(session: Session, run_id: UUID, tender_id: UUID, model: str = "") -> None:
    """把 finding 台账同步成现有 tender.meta['ai_review'] 结构，兼容总览/检查页。"""
    rows = list(
        session.scalars(
            select(AgentFinding)
            .where(AgentFinding.run_id == run_id)
            .order_by(AgentFinding.section_seq, AgentFinding.created_at)
        )
    )
    active_statuses = ("open", "fixing", "fixed_candidate", "needs_user", "rolled_back")
    active = [r for r in rows if r.status in active_statuses]
    findings = [
        {
            "severity": r.severity,
            "category": r.category,
            "section_seq": r.section_seq,
            "quote": r.quote,
            "issue": r.issue,
            "suggestion": r.suggestion,
            "status": r.status,
            "finding_id": str(r.id),
        }
        for r in active
    ]
    stats = {
        "total": len(findings),
        "high": sum(1 for f in findings if f["severity"] == "high"),
        "medium": sum(1 for f in findings if f["severity"] == "medium"),
        "low": sum(1 for f in findings if f["severity"] == "low"),
        "sections": len({f["section_seq"] for f in findings}),
        "batches": 0,
        "chars": 0,
    }
    result = {
        "at": _now_label(),
        "model": model or "agent-workflow",
        "stale": False,
        "stale_reason": None,
        "stats": stats,
        "findings": findings,
    }
    tender = session.get(Tender, tender_id)
    if tender is not None:
        tender.meta = {**(tender.meta or {}), "ai_review": result}


def review_sections(
    *,
    tender_id: UUID,
    run_id: UUID,
    cfg: Settings,
    usage: Any,
    bidder_text: str,
    decisions: list[dict[str, Any]] | None,
    conflicts: list[dict[str, Any]] | None,
    seqs: list[int] | None,
    iteration: int,
    max_attempts: int,
) -> dict[str, Any]:
    """对指定章节（None=全部 llm 章节）做独立审查，并更新 finding 台账。

    复审语义：只审查传入章节；传入章节里原本处于 fixed_candidate 且本轮没再出现的 finding 视为 verified。
    """
    from app.services.pipeline import read_artifact

    extract = read_artifact(tender_id, "extract")
    outline = read_artifact(tender_id, "outline")
    if not extract or not outline:
        raise RuntimeError("缺少抽取或大纲产物")
    with SessionLocal() as session:
        rows = list(
            session.scalars(select(Section).where(Section.tender_id == tender_id).order_by(Section.seq))
        )
    if not rows:
        raise RuntimeError("还没有正文，无法独立审查")

    target_rows = [r for r in rows if (r.strategy or "") == "llm" and (r.body or "").strip()]
    if seqs is not None:
        wanted = set(int(s) for s in seqs)
        target_rows = [r for r in target_rows if r.seq in wanted]
    target_rows.sort(key=lambda r: r.seq)
    if not target_rows:
        # 没有可审章节：直接按规则收敛
        return {"reviewed_seqs": [], "findings_seen": 0, "verified": 0, "new": 0}

    llm, model_name = _review_llm(cfg, usage)
    if not llm.available:
        raise RuntimeError("LLM 未配置：请检查 .env 的 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL")
    system = PROMPT_PATH.read_text(encoding="utf-8")
    context = review_context_block(
        extract,
        bidder_text,
        decision_block(decisions, conflicts),
    )
    outline_by_seq = {
        int(s["seq"]): s for s in outline.get("sections") or [] if isinstance(s, dict) and s.get("seq")
    }
    blocks: list[tuple[int, str]] = []
    for row in target_rows:
        meta = outline_by_seq.get(row.seq, {})
        ids = [int(i) for i in meta.get("score_item_ids") or [] if str(i).isdigit()]
        score_names = [
            str(s.get("factor") or "")
            for s in extract.get("scores") or []
            if isinstance(s, dict) and int(s.get("seq") or 0) in ids
        ]
        heading = f"### 第 {row.seq} 章：{row.title}"
        if score_names:
            heading += f"（对应评分项：{'；'.join(x for x in score_names if x)}）"
        blocks.append((row.seq, f"{heading}\n{(row.body or '').strip()}"))
    batches = make_batches(blocks, cfg.review_batch_chars)
    bodies = {row.seq: (row.body or "") for row in target_rows}
    row_by_seq = {row.seq: row for row in target_rows}
    per_batch = max(1, cfg.review_max_findings_per_batch)
    total_limit = max(1, cfg.review_max_findings_total)
    cleaned_all: list[dict[str, Any]] = []
    seen_keys: set[tuple[int, str, str]] = set()

    for idx, batch in enumerate(batches, start=1):
        chapter_text = "\n\n".join(text_value for _seq, text_value in batch)
        user = (
            f"{context}\n\n"
            f"【待审查成稿（第 {idx}/{len(batches)} 批）】\n{chapter_text}\n\n"
            f"这一批最多输出 {per_batch} 条 findings，按严重度从高到低。"
        )
        try:
            raw = llm.call_json(system, user)
        except LLMUnavailable as exc:
            raise RuntimeError(f"独立审查调用失败：{exc}") from exc
        cleaned = normalize_findings(raw, bodies, max_findings=per_batch)
        for item in cleaned:
            key = (int(item["section_seq"]), item["quote"][:40], item["issue"][:40])
            if key in seen_keys:
                continue
            seen_keys.add(key)
            cleaned_all.append(item)
            if len(cleaned_all) >= total_limit:
                break
        if len(cleaned_all) >= total_limit:
            break

    reviewed_seqs = [row.seq for row in target_rows]
    stats = {"new": 0, "reopened": 0, "verified": 0, "seen": len(cleaned_all)}
    with SessionLocal() as session, session.begin():
        existing = {
            f.fingerprint: f
            for f in session.scalars(select(AgentFinding).where(AgentFinding.run_id == run_id))
        }
        seen_ids: set[UUID] = set()
        for item in cleaned_all:
            seq = int(item["section_seq"])
            row = row_by_seq.get(seq)
            if row is None:
                continue
            fp = store.finding_fingerprint(seq, item["category"], item["quote"], item["issue"])
            auto_ok = auto_fixable_policy(row, item)
            finding = existing.get(fp) or session.scalar(
                select(AgentFinding).where(
                    AgentFinding.run_id == run_id, AgentFinding.fingerprint == fp
                )
            )
            if finding is not None:
                finding.last_seen_iteration = iteration
                finding.severity = item["severity"]
                finding.category = item["category"]
                finding.quote = item["quote"]
                finding.issue = item["issue"]
                finding.suggestion = item["suggestion"]
                finding.section_id = row.id
                finding.auto_fixable = auto_ok
                if finding.status in ("verified", "fixed", "wont_fix", "accepted", "needs_user"):
                    # 已关闭/待人工的问题又被审出来：重新打开；待人工的保持待人工
                    if finding.status == "needs_user":
                        finding.requires_user_input = True
                    elif finding.status == "wont_fix":
                        finding.status = "wont_fix"
                    else:
                        finding.status = "open" if auto_ok and finding.attempts < max_attempts else "needs_user"
                        finding.requires_user_input = finding.status == "needs_user"
                        stats["reopened"] += 1
                elif finding.status in ("fixed_candidate",):
                    # 修完又被同一轮复审指出：回到 open（尝试次数已计入）
                    finding.status = "open" if finding.attempts < max_attempts else "needs_user"
                    finding.requires_user_input = finding.status == "needs_user"
                    stats["reopened"] += 1
                seen_ids.add(finding.id)
            else:
                if auto_ok:
                    status = "open"
                elif item["severity"] == "low":
                    status = "wont_fix"
                else:
                    status = "needs_user"
                finding = AgentFinding(
                    run_id=run_id,
                    tender_id=tender_id,
                    section_id=row.id,
                    section_seq=seq,
                    fingerprint=fp,
                    severity=item["severity"],
                    category=item["category"],
                    quote=item["quote"],
                    issue=item["issue"],
                    suggestion=item["suggestion"],
                    evidence_refs=[],
                    source="review",
                    auto_fixable=auto_ok,
                    requires_user_input=status == "needs_user",
                    status=status,
                    attempts=0,
                    max_attempts=max_attempts,
                    first_seen_iteration=iteration,
                    last_seen_iteration=iteration,
                )
                session.add(finding)
                session.flush()
                existing[fp] = finding
                seen_ids.add(finding.id)
                stats["new"] += 1
            store.add_memory(
                session,
                run_id,
                "section_summary",
                f"第 {seq} 章审查：{item['severity']} / {item['category']}：{item['issue'][:120]}",
                section_id=row.id,
                finding_id=finding.id,
                iteration=iteration,
                content={"quote": item["quote"], "issue": item["issue"]},
            )

        def _mark_verified(finding: AgentFinding) -> None:
            attempts = list(
                session.scalars(
                    select(AgentFixAttempt).where(AgentFixAttempt.finding_id == finding.id)
                )
            )
            for attempt in attempts:
                if attempt.status == "applied":
                    attempt.status = "verified"

        # 传入章节里之前修过、但本轮复审不再出现的 finding → 验证通过
        reviewed_id_set = {row_by_seq[seq].id for seq in reviewed_seqs if seq in row_by_seq}
        for finding in existing.values():
            if finding.section_id not in reviewed_id_set:
                continue
            if finding.id in seen_ids:
                continue
            if finding.status == "fixed_candidate":
                finding.status = "verified"
                finding.last_seen_iteration = iteration
                _mark_verified(finding)
                stats["verified"] += 1
            elif finding.status in ("open", "fixing") and finding.attempts > 0:
                finding.status = "verified"
                finding.last_seen_iteration = iteration
                _mark_verified(finding)
                stats["verified"] += 1

        sync_ai_review(session, run_id, tender_id, model_name)

    return {
        "reviewed_seqs": reviewed_seqs,
        "findings_seen": len(cleaned_all),
        "new": stats["new"],
        "reopened": stats["reopened"],
        "verified": stats["verified"],
        "model": model_name,
    }
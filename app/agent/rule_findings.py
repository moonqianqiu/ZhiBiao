"""把 24 条规则检查里的 must_fix 问题纳入自动修复台账。

分类原则：
- 内容/表述类且位于模型生成的章节：允许 AI 自动或辅助修复；
- 缺资料、报价、签章、模板章等问题：标记为「需补资料 / 人工处理」，不编造事实。
"""

from __future__ import annotations

import hashlib
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.models import AgentFinding, AgentFixAttempt, Issue, Section

RULE_AUTO_FIXABLE = {"R02", "R04", "R05", "R06", "R07", "R08", "R13", "R14", "R22", "R23"}
RULE_NEED_DATA = {"R09", "R10", "R11", "R12", "R15", "R16", "R17", "R24"}
RULE_MANUAL = {"R01", "R03", "R18", "R19", "R20", "R21"}

_MANUAL_HINT = {
    "R24": "请到「待填」补充资料后回填，或手动填写具体信息；AI 不代填日期、金额、证照等事实。",
    "R09": "请先在投标人资料/知识库补充资质证照，再重新核验。",
    "R10": "请补充类似业绩证明材料后再核验。",
    "R11": "请补充项目管理人员及证书资料后再核验。",
    "R12": "请补充技术参数与响应数据后再核验，AI 不编造参数。",
    "R15": "请到报价环节核对投标总价是否超最高限价。",
    "R16": "请到报价环节核对总价与分项之和是否一致。",
    "R17": "请到报价环节完善开标一览表。",
    "R21": "请到对应章节补签字/盖章位置；签章属于人工操作，AI 不代签。",
    "R01": "请先检查大纲与章节结构，缺失章节需要补充或调整大纲。",
    "R03": "请检查评分项与章节的对应关系，必要时补充大纲章节。",
    "R18": "请检查目录标题与大纲是否一致，可重新生成目录。",
    "R19": "请重新导出并核对目录页码。",
    "R20": "请检查章节编号与大纲是否一致。",
}
_TEMPLATE_HINT = "该问题位于模板/固定格式章节，AI 只改模型生成章节，请手动修改模板或对应资料。"


def finding_fingerprint(rule_id: str) -> str:
    return hashlib.sha256(f"rule|{rule_id}".encode("utf-8")).hexdigest()


def _find_llm_target(session: Session, tender_id: UUID) -> Section | None:
    rows = list(
        session.scalars(
            select(Section)
            .where(Section.tender_id == tender_id, Section.strategy == "llm")
            .order_by(Section.seq)
        )
    )
    if not rows:
        return None
    for keyword in ("承诺", "响应", "投标函", "商务", "偏离"):
        for row in rows:
            if keyword in (row.title or ""):
                return row
    return rows[0]


def resolve_issue_section(session: Session, tender_id: UUID, issue: Issue) -> Section | None:
    """找到问题要落到哪一章；R14 承诺覆盖不足没有单一章节，优先选响应/承诺类模型章。"""
    if issue.rule_id == "R14":
        return _find_llm_target(session, tender_id)
    candidates: list[Section] = []
    if issue.section_id:
        row = session.get(Section, issue.section_id)
        if row is not None and row.tender_id == tender_id:
            candidates.append(row)
    for loc in issue.locations or []:
        sid = loc.get("section_id") if isinstance(loc, dict) else None
        if sid:
            row = session.get(Section, int(sid))
            if row is not None and row.tender_id == tender_id and row not in candidates:
                candidates.append(row)
    if not candidates:
        return None
    for row in candidates:
        if (row.strategy or "") == "llm":
            return row
    return candidates[0]


def classify_rule_issue(session: Session, tender_id: UUID, issue: Issue) -> dict[str, Any]:
    section = resolve_issue_section(session, tender_id, issue)
    rule_id = issue.rule_id or ""
    is_llm = bool(section is not None and (section.strategy or "") == "llm")
    has_body = bool(section is not None and (section.body or "").strip())
    if rule_id in RULE_AUTO_FIXABLE and is_llm and (has_body or rule_id == "R02"):
        return {
            "auto_fixable": True,
            "category": f"规则 {rule_id}",
            "section": section,
            "suggestion": issue.suggestion or "由 AI 生成最小修改补丁，确认后写回并自动重检。",
        }
    if rule_id in RULE_AUTO_FIXABLE and section is not None and not is_llm:
        return {
            "auto_fixable": False,
            "category": f"人工处理（{rule_id}）",
            "section": section,
            "suggestion": _TEMPLATE_HINT,
        }
    if rule_id in RULE_NEED_DATA:
        return {
            "auto_fixable": False,
            "category": f"需补资料（{rule_id}）",
            "section": section,
            "suggestion": _MANUAL_HINT.get(rule_id, "请补充对应资料后再重新核验。"),
        }
    return {
        "auto_fixable": False,
        "category": f"人工处理（{rule_id}）",
        "section": section,
        "suggestion": _MANUAL_HINT.get(rule_id, issue.suggestion or "请人工核对处理后再重新检查。"),
    }


def _mark_attempts_verified(session: Session, finding: AgentFinding) -> None:
    for attempt in session.scalars(
        select(AgentFixAttempt).where(AgentFixAttempt.finding_id == finding.id)
    ):
        if attempt.status == "applied":
            attempt.status = "verified"


def sync_rule_findings(
    session: Session,
    run_id: UUID,
    tender_id: UUID,
    iteration: int = 0,
    max_attempts: int = 2,
) -> dict[str, int]:
    """把当前 must_fix 规则问题同步为 finding 台账；已消除的规则 finding 自动验证通过。"""
    issues = list(
        session.scalars(
            select(Issue)
            .where(Issue.tender_id == tender_id, Issue.state == "must_fix")
            .order_by(Issue.rule_id)
        )
    )
    existing = list(
        session.scalars(
            select(AgentFinding).where(AgentFinding.run_id == run_id, AgentFinding.source == "rule")
        )
    )
    by_fp = {f.fingerprint: f for f in existing}
    seen: set[str] = set()
    auto_count = 0
    manual_count = 0
    for issue in issues:
        fp = finding_fingerprint(issue.rule_id)
        seen.add(fp)
        cls = classify_rule_issue(session, tender_id, issue)
        section: Section | None = cls["section"]
        auto_ok = bool(cls["auto_fixable"] and section is not None)
        suggestion = str(issue.suggestion or cls["suggestion"] or "")
        finding = by_fp.get(fp)
        if finding is None:
            finding = AgentFinding(
                run_id=run_id,
                tender_id=tender_id,
                section_id=section.id if section else None,
                section_seq=section.seq if section else 0,
                fingerprint=fp,
                severity="high",
                category=cls["category"],
                quote=issue.quote or "",
                issue=issue.message or f"{issue.rule_id} 规则检查未通过",
                suggestion=suggestion,
                evidence_refs=[],
                source="rule",
                auto_fixable=auto_ok,
                requires_user_input=not auto_ok,
                status="open" if auto_ok else "needs_user",
                attempts=0,
                max_attempts=max_attempts,
                first_seen_iteration=iteration,
                last_seen_iteration=iteration,
            )
            session.add(finding)
            session.flush()
            by_fp[fp] = finding
        else:
            finding.section_id = section.id if section else None
            finding.section_seq = section.seq if section else 0
            finding.category = cls["category"]
            finding.quote = issue.quote or ""
            finding.issue = issue.message or finding.issue
            finding.suggestion = suggestion
            finding.auto_fixable = auto_ok
            finding.last_seen_iteration = iteration
            if finding.status != "accepted":
                if auto_ok and finding.status in ("fixed_candidate", "verified", "rolled_back", "needs_user"):
                    finding.status = "open" if finding.attempts < max_attempts else "needs_user"
                if not auto_ok and finding.status in ("open", "fixing", "fixed_candidate", "verified"):
                    finding.status = "needs_user"
            if finding.status == "needs_user":
                finding.requires_user_input = True
            elif finding.status in ("open", "fixing", "fixed_candidate", "verified", "accepted"):
                finding.requires_user_input = False
        if finding.status == "needs_user" or not auto_ok:
            manual_count += 1
        if auto_ok and finding.status in ("open", "fixing"):
            auto_count += 1
    # 规则已经不再 must_fix：对应 finding 自动验证通过
    for fp, finding in by_fp.items():
        if fp in seen:
            continue
        if finding.status == "accepted":
            continue
        if finding.status in ("open", "fixing", "fixed_candidate", "needs_user", "rolled_back"):
            finding.status = "verified" if (finding.attempts > 0 or finding.status == "fixed_candidate") else "wont_fix"
            finding.requires_user_input = False
            finding.last_seen_iteration = iteration
            if finding.status == "verified":
                _mark_attempts_verified(session, finding)
    return {"issues": len(issues), "auto_fixable": auto_count, "manual": manual_count}
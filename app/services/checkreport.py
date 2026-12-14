"""把库里的检查结果拼成自查表需要的 payload。

只读：不改库、不跑模型。页面按钮和 e2e 都走这一份，避免两处口径不一致。
"""

from __future__ import annotations

from pathlib import Path
from uuid import UUID

from sqlalchemy import select

from app.core.db import SessionLocal
from app.core.models import Issue, Section, Tender, TenderFact
from app.rules.registry import get as get_rule
from app.services.placeholders import find_placeholders


def _rule_title(rule_id: str) -> str:
    try:
        return get_rule(rule_id).title
    except KeyError:
        return ""


def build_payload(tender_id: UUID) -> tuple[dict, dict[str, str]]:
    """返回 (payload, meta)；meta 只用于页眉和标题。"""
    from app.config import get_settings

    with SessionLocal() as session:
        tender = session.get(Tender, tender_id)
        if tender is None:
            raise RuntimeError("招标文件记录不存在")
        facts = {
            f.fact_key: f.value
            for f in session.scalars(select(TenderFact).where(TenderFact.tender_id == tender_id))
        }
        issue_rows = session.scalars(
            select(Issue).where(Issue.tender_id == tender_id).order_by(Issue.rule_id, Issue.id)
        ).all()
        section_rows = session.scalars(
            select(Section).where(Section.tender_id == tender_id).order_by(Section.seq)
        ).all()
        placeholders = find_placeholders(section_rows, get_settings().placeholder_patterns)
        meta_all = tender.meta or {}

    sec_meta = {s.id: (s.seq, s.title) for s in section_rows}
    issues = [
        {
            "rule_id": row.rule_id,
            "title": _rule_title(row.rule_id),
            "state": row.state,
            "severity": row.severity,
            "page": row.page,
            "message": row.message,
            "suggestion": row.suggestion,
            "reason": row.reason,
            "locations": [
                {
                    "seq": sec_meta.get(loc.get("section_id"), (None, ""))[0],
                    "title": sec_meta.get(loc.get("section_id"), (None, ""))[1],
                    "hint": loc.get("hint") or "",
                }
                for loc in (row.locations or [])
            ],
        }
        for row in issue_rows
    ]
    states = {s: sum(1 for i in issues if i["state"] == s) for s in ("pass", "must_fix", "unverifiable")}
    stats = meta_all.get("issue_stats") or {}
    payload = {
        "tender": {"filename": tender.filename, "page_count": tender.page_count},
        "stats": {**stats, **states, "rules": stats.get("rules", len(issues)), "checks": len(issues)},
        "blockers": sum(
            1 for i in issues if i["state"] == "must_fix" and i["severity"] == "blocker"
        ),
        "issues": issues,
        "placeholders": [
            {
                "title": p.title,
                "location": p.location,
                "pattern": p.pattern,
                "count": p.count,
            }
            for p in placeholders
        ],
    }
    meta = {"project_name": facts.get("project_name") or ""}
    return payload, meta


def report_out_path(tender_id: UUID) -> Path:
    """固定文件名：每次覆盖，不进导出历史（那是正式标书的账）。"""
    from app.config import get_settings

    cfg = get_settings()
    cfg.ensure_dirs()
    return cfg.export_dir / f"{tender_id}-check.docx"


def build_and_save(tender_id: UUID) -> Path:
    from app.export.report_docx import build_report

    payload, meta = build_payload(tender_id)
    return build_report(payload, meta, report_out_path(tender_id))
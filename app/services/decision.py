"""一页纸决策单：把台账、三态检查、评分覆盖、暗标风险与截止时间收在一页。

只读汇总，不修改库里的检查结果。页面可直接打印或借浏览器“另存为 PDF”。
原文跳页由前端配合 `/api/tenders/{id}/pdf#page=N` 与 `/pages/{page_no}` 完成。
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.rules.registry import get as get_rule
from app.services import anonymity, clarify, matrix, selfcheck

TZ = ZoneInfo("Asia/Shanghai")

FACT_LABELS: tuple[tuple[str, str], ...] = (
    ("project_name", "项目名称"),
    ("project_code", "项目编号"),
    ("tenderer", "招标人"),
    ("price_cap", "最高投标限价"),
    ("budget", "预算金额"),
    ("duration", "工期 / 服务期"),
    ("deadline", "投标截止时间"),
    ("bid_validity", "投标有效期"),
    ("deposit", "投标保证金"),
    ("site", "建设地点"),
    ("scope", "招标范围"),
)

_DATE_RE = re.compile(r"(\d{4})\s*[年\-/.]\s*(\d{1,2})\s*[月\-/.]\s*(\d{1,2})\s*日?")
_TIME_RE = re.compile(r"(上午|下午|中午|晚上)?\s*(\d{1,2})\s*(?:[:：时点])\s*(\d{1,2})?")
_LEVEL_ORDER = {"high": 0, "medium": 1, "low": 2}
_SOURCE_ORDER = {"check": 0, "review": 1, "clarify": 2, "selfcheck": 3, "anonymity": 4, "matrix": 5}


def _rule_title(rule_id: str) -> str:
    try:
        return get_rule(rule_id).title
    except KeyError:
        return rule_id


def parse_deadline(text: str | None) -> datetime | None:
    """从台账里的中文 / ISO 时间文本解析截止时间（默认北京时间）。解析不了返回 None。"""
    raw = (text or "").strip()
    if not raw:
        return None
    dm = _DATE_RE.search(raw)
    if not dm:
        return None
    year, month, day = int(dm.group(1)), int(dm.group(2)), int(dm.group(3))
    rest = raw[dm.end() :]
    hour, minute = 0, 0
    tm = _TIME_RE.search(rest)
    if tm:
        hour = int(tm.group(2))
        minute = int(tm.group(3) or 0)
        ampm = tm.group(1) or ""
        if ampm in {"下午", "晚上"} and hour < 12:
            hour += 12
        elif ampm == "中午" and hour < 11:
            hour += 12
    try:
        return datetime(year, month, day, hour, minute, tzinfo=TZ)
    except ValueError:
        return None


def countdown(deadline_text: str | None, now: datetime | None = None) -> dict[str, Any]:
    """按北京时间算距截标的剩余时间；解析失败如实说明，不猜日期。"""
    current = now or datetime.now(TZ)
    if current.tzinfo is None:
        current = current.replace(tzinfo=TZ)
    raw = (deadline_text or "").strip()
    if not raw:
        return {
            "deadline": "",
            "parsed": False,
            "expired": False,
            "days": None,
            "hours": None,
            "minutes": None,
            "total_hours": None,
            "urgent": False,
            "note": "台账里没有投标截止时间",
        }
    target = parse_deadline(raw)
    if target is None:
        return {
            "deadline": raw,
            "parsed": False,
            "expired": False,
            "days": None,
            "hours": None,
            "minutes": None,
            "total_hours": None,
            "urgent": False,
            "note": "投标截止时间格式未能解析，请人工确认或修改",
        }
    seconds = (target - current).total_seconds()
    expired = seconds <= 0
    remaining = max(0, int(seconds))
    days, rem = divmod(remaining // 60, 24 * 60)
    hours, minutes = divmod(rem, 60)
    return {
        "deadline": raw,
        "parsed": True,
        "deadline_iso": target.isoformat(),
        "expired": expired,
        "days": days,
        "hours": hours,
        "minutes": minutes,
        "total_hours": round(remaining / 3600, 1),
        "urgent": (not expired) and remaining <= 72 * 3600,
        "note": "已超过投标截止时间" if expired else "",
    }


def _fact_value(row) -> str:
    value = (row.value or "").strip()
    unit = (row.unit or "").strip()
    if unit and unit not in value:
        return f"{value} {unit}".strip()
    return value


def _risk(
    level: str,
    source: str,
    kind: str,
    title: str,
    detail: str,
    *,
    page: int | None = None,
    section_id: int | None = None,
    hint: str = "",
) -> dict[str, Any]:
    return {
        "level": level,
        "source": source,
        "kind": kind,
        "title": title,
        "detail": detail,
        "page": page,
        "section_id": section_id,
        "hint": hint,
    }


def _load_context(session, tender_id: UUID):
    from app.core.models import Issue, RejectItem, Section, Tender, TenderDocument, TenderFact

    tender = session.get(Tender, tender_id)
    if tender is None or tender.deleted_at is not None:
        raise RuntimeError("招标文件不存在")
    facts_by_key = {
        f.fact_key: f
        for f in session.scalars(select(TenderFact).where(TenderFact.tender_id == tender_id)).all()
    }
    issues = session.scalars(
        select(Issue).where(Issue.tender_id == tender_id).order_by(Issue.rule_id, Issue.id)
    ).all()
    rejects = session.scalars(
        select(RejectItem).where(RejectItem.tender_id == tender_id).order_by(RejectItem.id)
    ).all()
    sections = session.scalars(
        select(Section).where(Section.tender_id == tender_id).order_by(Section.seq)
    ).all()
    attachment_count = len(
        session.scalars(
            select(TenderDocument.id).where(
                TenderDocument.tender_id == tender_id,
                TenderDocument.doc_type != "main",
            )
        ).all()
    )
    return tender, facts_by_key, issues, rejects, sections, attachment_count


def _project_facts(facts_by_key) -> list[dict[str, Any]]:
    rows = []
    for key, label in FACT_LABELS:
        row = facts_by_key.get(key)
        if row is None:
            continue
        rows.append(
            {
                "key": key,
                "label": label,
                "value": _fact_value(row),
                "page": row.page,
                "state": row.state or "ok",
                "source_quote": row.source_quote or "",
            }
        )
    return rows


def _check_summary(issues, tender) -> tuple[dict[str, int], int, bool, str]:
    pass_n = sum(1 for i in issues if i.state == "pass")
    must_n = sum(1 for i in issues if i.state == "must_fix")
    unv_n = sum(1 for i in issues if i.state == "unverifiable")
    blockers = sum(
        1 for i in issues if i.state == "must_fix" and (i.severity or "major") == "blocker"
    )
    can_export = bool((tender.meta or {}).get("can_export")) and blockers == 0
    if blockers:
        verdict = f"暂不可提交：存在 {blockers} 条 blocker 级问题，必须先修复。"
    elif must_n:
        verdict = f"可以导出，但还有 {must_n} 条必须修，建议先处理后提交。"
    elif unv_n:
        verdict = f"没有必须修，有 {unv_n} 条无法核验，建议补齐数据后复核。"
    else:
        verdict = "检查全部通过，可以提交。"
    three_state = {
        "total": len(issues),
        "pass": pass_n,
        "must_fix": must_n,
        "unverifiable": unv_n,
    }
    return three_state, blockers, can_export, verdict


def _check_risks(issues) -> list[dict[str, Any]]:
    risks = []
    for row in issues:
        if row.state == "must_fix":
            kind = "阻断项" if (row.severity or "major") == "blocker" else "必须修"
            risks.append(
                _risk(
                    "high",
                    "check",
                    kind,
                    f"{row.rule_id} {_rule_title(row.rule_id)}",
                    row.message or "规则判定必须修",
                    page=row.page,
                    section_id=row.section_id,
                    hint=row.suggestion or "",
                )
            )
        elif row.state == "unverifiable":
            risks.append(
                _risk(
                    "medium",
                    "check",
                    "无法核验",
                    f"{row.rule_id} {_rule_title(row.rule_id)}",
                    row.reason or row.message or "规则无法判定",
                    page=row.page,
                    section_id=row.section_id,
                    hint=row.suggestion or "",
                )
            )
    return risks


def _load_selfcheck(session, tender_id: UUID):
    self_result = selfcheck.build(session, tender_id)
    risks = []
    for finding in self_result.findings:
        detail = "；".join(
            f"p{item.page} {item.value}" for item in finding.items[:4] if item.value
        ) or finding.note
        risks.append(
            _risk(
                "medium",
                "selfcheck",
                "招标文件矛盾",
                finding.title,
                detail,
                page=finding.items[0].page if finding.items else None,
                hint=finding.note,
            )
        )
    return self_result, risks


def _load_consistency(session, tender_id: UUID):
    try:
        consistency = clarify.build_consistency(session, tender_id)
    except Exception as exc:  # noqa: BLE001 - 汇总页不因附件对账失败整体报错
        consistency = {"summary": {}, "items": [], "error": f"{type(exc).__name__}: {exc}"}
    conflict_items = [i for i in consistency.get("items", []) if i.get("state") == "conflict"]
    risks = []
    for item in conflict_items:
        source_name = item.get("document_name") or "澄清/答疑"
        risks.append(
            _risk(
                "medium",
                "clarify",
                "澄清冲突",
                f"澄清与主文件冲突：{item.get('label') or item.get('fact_key')}",
                f"主文件：{item.get('main_value') or '未抽取'}；{source_name}：{item.get('doc_value') or '—'}",
                page=item.get("page") or item.get("main_page"),
                hint=item.get("message") or "",
            )
        )
    return consistency, conflict_items, risks


def _load_anonymity(session, tender_id: UUID):
    try:
        anon = anonymity.scan_tender(session, tender_id)
    except Exception as exc:  # noqa: BLE001 - 汇总页不因扫描失败整体报错
        anon = {
            "items": [],
            "duplicates": [],
            "stats": {"high": 0, "medium": 0, "low": 0, "pass": 0, "duplicate_groups": 0},
            "error": f"{type(exc).__name__}: {exc}",
        }
    risks = []
    for item in anon.get("items", []):
        if item.get("risk") not in {"high", "medium"}:
            continue
        snippet = ""
        if item.get("locations"):
            snippet = str(item["locations"][0].get("snippet") or "")[:120]
        risks.append(
            _risk(
                item["risk"],
                "anonymity",
                "暗标高风险" if item["risk"] == "high" else "暗标提醒",
                item.get("label") or "暗标自检",
                item.get("message") or "",
                hint="；".join(x for x in (item.get("suggestion") or "", snippet) if x),
            )
        )
    return anon, risks


def _load_matrix(session, tender_id: UUID):
    try:
        matrix_payload = matrix.build(session, tender_id)
    except Exception as exc:  # noqa: BLE001
        matrix_payload = {
            "items": [],
            "stats": {"total": 0, "error": f"{type(exc).__name__}: {exc}"},
            "status_labels": {},
        }
    risks = []
    for item in matrix_payload.get("items", []):
        if item.get("status") != "partial":
            continue
        risks.append(
            _risk(
                "low",
                "matrix",
                "评分覆盖偏低",
                f"评分项：{item.get('factor') or '—'}",
                item.get("reason") or "",
                page=item.get("page"),
                section_id=item.get("primary_section_id"),
                hint="到「读标台账 → 响应矩阵」查看对应章节",
            )
        )
    return matrix_payload, risks


def _sort_risks(risks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    risks.sort(
        key=lambda r: (
            _LEVEL_ORDER.get(r["level"], 9),
            _SOURCE_ORDER.get(r["source"], 9),
            r.get("title") or "",
        )
    )
    return risks[:16]


def _redlines(rejects) -> list[dict[str, Any]]:
    rows = [
        {
            "id": r.id,
            "clause": r.clause,
            "stage": r.stage or "evaluation",
            "stage_label": "开标判无效" if (r.stage or "evaluation") == "opening" else "评审否决",
            "page": r.page,
            "source_quote": r.source_quote or "",
        }
        for r in rejects
    ]
    rows.sort(key=lambda r: (0 if r["stage"] == "opening" else 1, r["id"]))
    return rows


def _unresolved_items(matrix_payload: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "seq": i.get("seq"),
            "factor": i.get("factor"),
            "standard": i.get("standard"),
            "max_score": i.get("max_score"),
            "page": i.get("page"),
            "status": i.get("status"),
            "status_label": i.get("status_label"),
            "reason": i.get("reason"),
            "primary_section_id": i.get("primary_section_id"),
            "primary_section_seq": i.get("primary_section_seq"),
            "primary_section_title": i.get("primary_section_title"),
        }
        for i in matrix_payload.get("items", [])
        if i.get("status") in {"must_fix", "unverifiable", "partial"}
    ]


def _strategy_counts(sections) -> dict[str, int]:
    counts = {"llm": 0, "template": 0, "quoted": 0, "placeholder": 0, "heading": 0, "other": 0}
    for sec in sections:
        key = sec.strategy if sec.strategy in counts else "other"
        counts[key] += 1
    return counts


def _review_risks(meta: dict[str, Any], sections) -> list[dict[str, Any]]:
    review = meta.get("ai_review") if isinstance(meta.get("ai_review"), dict) else None
    findings = review.get("findings") if review and isinstance(review.get("findings"), list) else []
    if not findings:
        return []
    stale = bool(review.get("stale"))
    sec_by_seq = {sec.seq: sec for sec in sections}
    risks = []
    for finding in findings:
        if not isinstance(finding, dict):
            continue
        issue = str(finding.get("issue") or "").strip()
        if not issue:
            continue
        severity = str(finding.get("severity") or "medium").lower()
        level = severity if severity in _LEVEL_ORDER else "medium"
        try:
            seq = int(finding.get("section_seq"))
        except (TypeError, ValueError):
            seq = 0
        sec = sec_by_seq.get(seq)
        category = str(finding.get("category") or "修改建议").strip()
        suffix = f"《{sec.title}》" if sec is not None else ""
        title = f"AI 审查{'（已过期）' if stale else ''} · {category} · 第 {seq} 章{suffix}"
        quote = str(finding.get("quote") or "").strip()
        detail = f"“{quote}” {issue}" if quote else issue
        risks.append(
            _risk(
                level,
                "review",
                category,
                title,
                detail,
                section_id=sec.id if sec is not None else None,
                hint=str(finding.get("suggestion") or "").strip(),
            )
        )
    return risks


def _review_summary(meta: dict[str, Any]) -> dict[str, Any]:
    review = meta.get("ai_review") if isinstance(meta.get("ai_review"), dict) else None
    review_stats = review.get("stats") if review and isinstance(review.get("stats"), dict) else {}
    review_findings = review.get("findings") if review and isinstance(review.get("findings"), list) else []
    return {
        "present": review is not None,
        "stale": bool(review.get("stale")) if review else False,
        "stale_reason": review.get("stale_reason") if review else None,
        "at": review.get("at") if review else None,
        "model": review.get("model") if review else None,
        "total": int(review_stats.get("total", len(review_findings))) if review else 0,
        "high": int(review_stats.get("high", 0)) if review else 0,
        "medium": int(review_stats.get("medium", 0)) if review else 0,
        "low": int(review_stats.get("low", 0)) if review else 0,
    }


def _conflict_items(conflict_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "label": i.get("label") or i.get("fact_key") or "",
            "main_value": i.get("main_value") or "",
            "doc_value": i.get("doc_value") or "",
            "document_name": i.get("document_name") or "",
            "page": i.get("page"),
            "main_page": i.get("main_page"),
            "message": i.get("message") or "",
        }
        for i in conflict_items[:8]
    ]


def build(session, tender_id: UUID) -> dict[str, Any]:
    tender, facts_by_key, issues, rejects, sections, attachment_count = _load_context(
        session, tender_id
    )
    project_facts = _project_facts(facts_by_key)
    deadline_text = _fact_value(facts_by_key["deadline"]) if "deadline" in facts_by_key else ""
    countdown_info = countdown(deadline_text)
    three_state, blockers, can_export, verdict = _check_summary(issues, tender)

    self_result, self_risks = _load_selfcheck(session, tender_id)
    consistency, conflict_items, clarify_risks = _load_consistency(session, tender_id)
    anon, anon_risks = _load_anonymity(session, tender_id)
    matrix_payload, matrix_risks = _load_matrix(session, tender_id)
    meta = tender.meta or {}
    risks = _sort_risks(
        _check_risks(issues)
        + _review_risks(meta, sections)
        + self_risks
        + clarify_risks
        + anon_risks
        + matrix_risks
    )
    risk_counts = {
        level: sum(1 for r in risks if r["level"] == level) for level in ("high", "medium", "low")
    }
    redlines = _redlines(rejects)
    mstats = matrix_payload.get("stats") or {}
    strategy_counts = _strategy_counts(sections)
    clarify_summary = consistency.get("summary") or {}

    return {
        "tender": {
            "id": str(tender_id),
            "filename": tender.filename,
            "page_count": int(tender.page_count or 0),
            "status": tender.status,
        },
        "generated_at": datetime.now(TZ).strftime("%Y-%m-%d %H:%M"),
        "verdict": verdict,
        "export": {"can_export": can_export, "blockers": blockers},
        "three_state": three_state,
        "countdown": countdown_info,
        "facts": project_facts,
        "redlines": {
            "total": len(redlines),
            "opening": sum(1 for r in redlines if r["stage"] == "opening"),
            "evaluation": sum(1 for r in redlines if r["stage"] != "opening"),
            "items": redlines[:10],
        },
        "score_matrix": {
            "stats": mstats,
            "unresolved": _unresolved_items(matrix_payload)[:10],
            "resolved_rate": mstats.get("coverage_rate", 0.0),
        },
        "selfcheck": {
            "findings": len(self_result.findings),
            "checked_pages": self_result.checked_pages,
        },
        "anonymity": {
            "stats": anon.get("stats") or {},
            "items": [
                {
                    "key": i.get("key"),
                    "label": i.get("label"),
                    "risk": i.get("risk"),
                    "count": i.get("count"),
                    "message": i.get("message"),
                }
                for i in anon.get("items", [])
                if i.get("risk") in {"high", "medium"}
            ],
            "duplicate_groups": len(anon.get("duplicates") or []),
            "error": anon.get("error"),
        },
        "risks": risks,
        "risk_counts": risk_counts,
        "ai": {
            "sections_total": len(sections) - strategy_counts["heading"],
            "heading_sections": strategy_counts["heading"],
            "model_sections": strategy_counts["llm"],
            "template_sections": strategy_counts["template"],
            "quoted_sections": strategy_counts["quoted"],
            "placeholder_sections": strategy_counts["placeholder"],
            "cited_sections": sum(1 for sec in sections if sec.citations),
            "citations": sum(len(sec.citations or []) for sec in sections),
            "review": _review_summary(meta),
        },
        "clarifications": {
            "attachments": attachment_count,
            "conflicts": int(clarify_summary.get("conflict", 0)),
            "consistent": int(clarify_summary.get("consistent", 0)),
            "unverifiable": int(clarify_summary.get("unverifiable", 0)),
            "items": _conflict_items(conflict_items),
            "error": consistency.get("error"),
        },
    }

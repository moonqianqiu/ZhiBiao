"""评分点响应矩阵：把 kind=score 的评分项串成“评分项 → 章节 → 响应状态”。

口径与 R03 / R10–R12 保持一致：
- 未映射且抽到了分值 → 必须修（同 R03）；
- 未映射且没抽到分值 → 无法核验（同 R03 的兜底）；
- 程序说明 / 否决 / 规则类因素 → 不需章节应答（同 is_respondable）；
- R10 业绩、R11 人员、R12 技术参数结论按关键词关联到对应评分项，
  有必须修 / 无法核验时覆盖显示状态，并保留关联规则说明。

矩阵是只读汇总，不修改任何规则结果；关键词覆盖只提示“正文里有没有出现
评分因素相关词”，不等同于评委打分，也不写回规则结论。
"""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from sqlalchemy import select

from app.rules._text import squash
from app.rules.scoring import is_respondable

STATUS_LABEL = {
    "responded": "已响应",
    "partial": "覆盖偏低",
    "must_fix": "必须修",
    "unverifiable": "无法核验",
    "not_required": "不需应答",
}

_STATUS_ORDER = {"must_fix": 0, "unverifiable": 1, "partial": 2, "responded": 3, "not_required": 4}
_COVERAGE_PARTIAL = 0.34
_RULE_KEYWORDS = {
    "R10": ("业绩", "类似项目", "合同"),
    "R11": ("人员", "项目经理", "技术负责人", "建造师", "证书"),
    "R12": ("技术参数", "技术偏离", "技术响应", "偏离"),
}
_KEYWORD_SPLIT = re.compile(r"[\s　,，、;；/／|｜（）()【】\[\]：:]+")


def _keywords(factor: str) -> list[str]:
    parts = [p.strip() for p in _KEYWORD_SPLIT.split(factor or "") if p.strip()]
    out: list[str] = []
    for part in parts:
        if len(part) >= 2 and part not in out:
            out.append(part)
    if not out and (factor or "").strip():
        out.append(factor.strip())
    return out[:8]


def _coverage(factor: str, text: str) -> tuple[float, list[str]]:
    """评分因素二元组在章节标题+正文里的覆盖率，返回 (0~1, 命中的词)。"""
    key = squash(factor)
    body = squash(text)
    if not key or not body:
        return 0.0, []
    if len(key) <= 2:
        hit = 1.0 if key in body else 0.0
    else:
        grams = {key[i : i + 2] for i in range(len(key) - 1)}
        hits = sum(1 for gram in grams if gram in body)
        hit = hits / len(grams) if grams else 0.0
    matched = [kw for kw in _keywords(factor) if squash(kw) and squash(kw) in body]
    return round(min(1.0, hit), 3), matched


def _as_dict(item: Any) -> dict[str, Any]:
    if isinstance(item, dict):
        return item
    return {
        "seq": getattr(item, "seq", 0),
        "factor": getattr(item, "factor", ""),
        "standard": getattr(item, "standard", "") or "",
        "max_score": getattr(item, "max_score", None),
        "page": getattr(item, "page", None),
    }


def compute_matrix(
    scores: list[Any],
    sections: list[dict[str, Any]],
    mapping: dict[int, list[int]],
    issues: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """纯函数：输入评分项、章节、映射与规则结果，输出矩阵 payload。"""
    issue_rows = issues or []
    sec_by_id = {int(s["id"]): s for s in sections if s.get("id") is not None}

    def related_for(seq: int, factor: str, standard: str) -> list[dict[str, Any]]:
        text = f"{factor} {standard}"
        out: list[dict[str, Any]] = []
        for row in issue_rows:
            rid = str(row.get("rule_id") or "")
            state = str(row.get("state") or "")
            if state == "pass":
                continue
            message = str(row.get("message") or "")
            reason = str(row.get("reason") or "")
            matched = False
            if rid == "R03":
                matched = f"「{factor}」" in message or (factor and factor in message)
            elif rid in _RULE_KEYWORDS:
                matched = any(k in text for k in _RULE_KEYWORDS[rid])
            if not matched:
                continue
            out.append(
                {
                    "rule_id": rid,
                    "state": state,
                    "message": message or reason,
                    "suggestion": row.get("suggestion") or "",
                    "reason": reason,
                    "section_id": row.get("section_id"),
                    "page": row.get("page"),
                }
            )
        return out

    items: list[dict[str, Any]] = []
    for raw in scores:
        score = _as_dict(raw)
        seq = int(score.get("seq") or 0)
        factor = str(score.get("factor") or "").strip()
        standard = str(score.get("standard") or "").strip()
        max_score = score.get("max_score")
        max_score = float(max_score) if max_score is not None else None

        mapped_ids = [int(i) for i in (mapping.get(seq) or []) if int(i) in sec_by_id]
        mapped = [sec_by_id[sid] for sid in mapped_ids]
        sec_text = "\n".join(f"{s.get('title', '')}\n{s.get('body', '')}" for s in mapped)
        coverage, matched = _coverage(factor, sec_text)
        per_sections = []
        for sid in mapped_ids:
            sec = sec_by_id[sid]
            sec_cov, _ = _coverage(factor, f"{sec.get('title', '')}\n{sec.get('body', '')}")
            per_sections.append(
                {
                    "section_id": sid,
                    "seq": sec.get("seq"),
                    "title": sec.get("title") or "",
                    "word_count": int(sec.get("word_count") or 0),
                    "coverage": sec_cov,
                }
            )
        related = related_for(seq, factor, standard)

        if not is_respondable(factor, standard):
            status = "not_required"
            reason = "程序说明 / 评审规则类因素，不要求单独章节应答"
        elif not mapped:
            if max_score is None:
                status = "unverifiable"
                reason = "没抽到该项分值，可能是否决条款或评审规则，无法确认是否需要章节（R03 口径）"
            else:
                status = "must_fix"
                reason = "评分项没有对应章节，评审时拿不到分（R03）"
        else:
            empty = all(int(s.get("word_count") or 0) == 0 for s in mapped) or not any(
                str(s.get("body") or "").strip() for s in mapped
            )
            if empty:
                status = "must_fix"
                reason = "已映射章节，但章节正文为空，无法响应评分点"
            elif coverage < _COVERAGE_PARTIAL:
                status = "partial"
                reason = f"章节已映射，但评分因素关键词覆盖率仅 {int(coverage * 100)}%，建议人工确认是否答到点上"
            else:
                status = "responded"
                reason = "已映射章节，正文包含评分因素相关关键词"
                if mapped:
                    reason += f"（覆盖率 {int(coverage * 100)}%）"

        # 关联规则只提升状态，不把“已通过”改成通过（通过项本来就不在 related 里）
        must_rules = [r for r in related if r["state"] == "must_fix"]
        unknown_rules = [r for r in related if r["state"] == "unverifiable"]
        if status != "not_required" and must_rules:
            status = "must_fix"
            reason = f"{must_rules[0]['rule_id']}：{must_rules[0]['message'] or must_rules[0]['reason']}"
        elif status != "not_required" and unknown_rules and status != "must_fix":
            status = "unverifiable"
            reason = f"{unknown_rules[0]['rule_id']}：{unknown_rules[0]['reason'] or unknown_rules[0]['message']}"

        items.append(
            {
                "seq": seq,
                "factor": factor,
                "standard": standard,
                "max_score": max_score,
                "page": score.get("page"),
                "status": status,
                "status_label": STATUS_LABEL[status],
                "reason": reason,
                "coverage": coverage,
                "matched_keywords": matched,
                "keywords": _keywords(factor),
                "sections": per_sections,
                "primary_section_id": per_sections[0]["section_id"] if per_sections else None,
                "primary_section_seq": per_sections[0]["seq"] if per_sections else None,
                "primary_section_title": per_sections[0]["title"] if per_sections else "",
                "related_rules": related,
            }
        )

    counts = {key: 0 for key in STATUS_LABEL}
    for item in items:
        counts[item["status"]] += 1
    required = len(items) - counts["not_required"]
    score_total = round(sum(i["max_score"] for i in items if i["max_score"] is not None), 2)
    missing_score = sum(
        1 for i in items if i["max_score"] is None and i["status"] != "not_required"
    )
    responded_value = round(
        sum(i["max_score"] for i in items if i["status"] == "responded" and i["max_score"] is not None), 2
    )
    partial_value = round(
        sum(i["max_score"] for i in items if i["status"] == "partial" and i["max_score"] is not None), 2
    )
    return {
        "items": items,
        "stats": {
            "total": len(items),
            "required": required,
            **counts,
            "score_total": score_total,
            "missing_score": missing_score,
            "responded_value": responded_value,
            "partial_value": partial_value,
            "coverage_rate": round(counts["responded"] / required, 3) if required else 0.0,
            "value_coverage": round(responded_value / score_total, 3) if score_total else 0.0,
            "hundred_scale_ok": abs(score_total - 100) < 0.01 if score_total else None,
        },
        "status_labels": STATUS_LABEL,
        "status_order": _STATUS_ORDER,
    }


def build(session, tender_id: UUID) -> dict[str, Any]:
    """从库里装配评分点响应矩阵。"""
    from app.core.models import Issue, ScoreItem, Section
    from app.services.pipeline import read_artifact

    scores = session.scalars(
        select(ScoreItem)
        .where(ScoreItem.tender_id == tender_id, ScoreItem.kind == "score")
        .order_by(ScoreItem.seq)
    ).all()
    section_rows = session.scalars(
        select(Section).where(Section.tender_id == tender_id).order_by(Section.seq)
    ).all()
    issue_rows = session.scalars(
        select(Issue).where(Issue.tender_id == tender_id).order_by(Issue.rule_id, Issue.id)
    ).all()

    sections = [
        {
            "id": s.id,
            "seq": s.seq,
            "title": s.title,
            "body": s.body or "",
            "word_count": int(s.word_count or 0),
        }
        for s in section_rows
    ]
    by_seq = {s.seq: s.id for s in section_rows}
    mapping: dict[int, list[int]] = {}
    outline = read_artifact(tender_id, "outline") or {}
    for sec in outline.get("sections", []) or []:
        db_id = by_seq.get(int(sec.get("seq") or 0))
        if db_id is None:
            continue
        for sid in sec.get("score_item_ids") or []:
            try:
                key = int(sid)
            except (TypeError, ValueError):
                continue
            mapping.setdefault(key, []).append(db_id)
    # 兼容可能写入 mapped_section_id 的旧数据 / 后续数据
    db_ids = {s.id for s in section_rows}
    for s in scores:
        mapped_id = getattr(s, "mapped_section_id", None)
        if mapped_id is not None and mapped_id in db_ids:
            bucket = mapping.setdefault(s.seq, [])
            if mapped_id not in bucket:
                bucket.append(mapped_id)

    issues = [
        {
            "rule_id": i.rule_id,
            "state": i.state,
            "message": i.message,
            "suggestion": i.suggestion,
            "reason": i.reason,
            "section_id": i.section_id,
            "page": i.page,
        }
        for i in issue_rows
    ]
    payload = compute_matrix(
        [
            {
                "seq": s.seq,
                "factor": s.factor,
                "standard": s.standard or "",
                "max_score": s.max_score,
                "page": s.page,
            }
            for s in scores
        ],
        sections,
        mapping,
        issues,
    )
    return payload
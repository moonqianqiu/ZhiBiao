"""把 extract / outline / gen 三份结果拼成规则检查上下文。

CLI 落库和离线评测都走这一份，避免"命令行检查"和"落库检查"口径不一致。
"""

from __future__ import annotations

from typing import Any

from app.outline.forms import FormItem, derive_required_forms
from app.rules.context import (
    CheckContext,
    FactView,
    PerformanceView,
    PersonView,
    PriceView,
    ScoreItemView,
    SectionView,
    TechParamView,
)


def build_context(
    extract: dict[str, Any],
    outline: dict[str, Any],
    gen: dict[str, Any],
    quote: dict[str, Any] | None = None,
    materials: dict[str, Any] | None = None,
    tech_params: list[dict[str, Any]] | None = None,
    export_check: dict[str, Any] | None = None,
) -> CheckContext:
    bodies = {d["seq"]: d for d in gen.get("sections", [])}
    sections = []
    for s in outline.get("sections", []):
        body = bodies.get(s["seq"])
        sections.append(
            SectionView(
                id=s["id"],
                seq=s["seq"],
                title=s["title"],
                body=(body or {}).get("body", ""),
                strategy=s["strategy"],
                target_words=s["target_words"],
                score_item_ids=s.get("score_item_ids") or [],
                word_count=(body or {}).get("word_count", 0),
                source_tag="quoted" if s["strategy"] == "quoted" else None,
            )
        )

    facts = {
        f["fact_key"]: FactView(
            key=f["fact_key"], value=f["value"], unit=f.get("unit"), state=f["state"], page=f.get("page")
        )
        for f in extract.get("facts", [])
    }
    required = [
        f.title
        for f in derive_required_forms(
            [FormItem(title=x["title"], page=x.get("page"), requirement=x.get("requirement") or "") for x in extract.get("formats", [])]
        )
    ]
    scores = [
        ScoreItemView(
            id=s.get("seq", i + 1),
            seq=s.get("seq", i + 1),
            kind=s.get("kind") or "score",
            factor=s["factor"],
            standard=s.get("standard", ""),
            max_score=s.get("max_score"),
            page=s.get("page"),
        )
        for i, s in enumerate(extract.get("scores", []))
    ]

    total = (quote or {}).get("total") or facts.get("bid_price")
    total_value = total.value if isinstance(total, FactView) else total
    if isinstance(total, FactView) and total.state != "ok":
        total_value = None
    if total_value is not None:
        total_value = str(total_value)
    items = [str(x) for x in ((quote or {}).get("items") or [])]
    price = PriceView(total=total_value, items=items) if total_value or items else None
    materials = materials or {}
    performances = [
        PerformanceView(**{k: str(x.get(k) or "") for k in ("name", "amount", "completed_at", "proof")})
        for x in (materials.get("performances") or [])
        if isinstance(x, dict)
    ]
    personnel = [
        PersonView(**{k: str(x.get(k) or "") for k in ("name", "role", "cert_no", "cert_expiry")})
        for x in (materials.get("personnel") or [])
        if isinstance(x, dict)
    ]
    techs = [
        TechParamView(
            item=str(x.get("item") or ""),
            required=str(x.get("required") or ""),
            offered=str(x.get("offered") or ""),
            deviation=str(x.get("deviation") or "unknown"),
        )
        for x in (tech_params or [])
        if isinstance(x, dict)
    ]
    return CheckContext(
        facts=facts,
        sections=sections,
        score_items=scores,
        reject_items=extract.get("rejects") or [],
        required_sections=required,
        price=price,
        performances=performances,
        personnel=personnel,
        tech_params=techs,
        export_check=export_check,
    )

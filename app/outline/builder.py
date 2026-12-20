"""大纲生成：确定性拼装，不调模型。

顺序（固定）：
1. 招标文件格式章要求的表单（照模板填写）
2. 资格与资信
3. 技术/服务类评分项，按关键词类别分章
4. 报价
5. 兜底：没归类的评分项一律进"其他评审因素应答"，保证映射率 100%

章节数超过上限时，把靠后的格式表单合并成一章，不删评分项章节。
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.config import Settings, get_settings
from app.outline.dto import OutlineResult, OutlineSection
from app.outline.forms import FormItem, derive_required_forms, is_container, strategy_for_form
from app.outline.keywords import (
    CATEGORIES,
    DOMAIN_CATEGORIES,
    FALLBACK_TITLE,
    MERGE_TITLE,
    PRICE_TITLE,
    QUALIFICATION_TITLE,
    detect_domain,
)
from app.rules.context import FactView
from app.rules.scoring import is_respondable


class ScoreItemBrief(BaseModel):
    id: int
    kind: str = "score"  # score | veto | rule；只有评分项才生成应答章节
    factor: str
    standard: str = ""
    max_score: float | None = None
    page: int | None = None


class _Draft(BaseModel):
    title: str
    strategy: str = "llm"
    score_item_ids: list[int] = Field(default_factory=list)
    source: str | None = None
    source_page: int | None = None
    reason: str | None = None
    order: int = 0


def classify(
    factor: str,
    standard: str = "",
    categories: tuple[tuple[str, tuple[str, ...]], ...] = CATEGORIES,
) -> str | None:
    """按关键词归类；命中多个时取关键词更长、位置更靠前的类别。"""
    text = f"{factor} {standard}"
    best: tuple[int, int, str] | None = None  # (位置, 词长, 类别)
    for name, words in categories:
        for w in words:
            pos = text.find(w)
            if pos < 0:
                continue
            key = (pos, -len(w), name)
            if best is None or key < best:
                best = key
    return best[2] if best else None


def _words(strategy: str, cfg: Settings) -> int:
    return {
        "quoted": cfg.outline_words_quoted,
        "template": cfg.outline_words_template,
        "placeholder": cfg.outline_words_placeholder,
        "llm": cfg.outline_words_llm,
        "heading": 0,
    }[strategy]


def _respondable(item: ScoreItemBrief) -> bool:
    # 抽取阶段已按 kind 分好类：否决条款、评标程序说明都不需要写章节应答。
    # NOT_RESPONDABLE 词表留着做第二道防线（老数据没有 kind 时仍靠它挡程序行）。
    return item.kind == "score" and is_respondable(item.factor, item.standard)


def build_outline(
    forms: list[FormItem],
    scores: list[ScoreItemBrief],
    *,
    facts: dict[str, FactView] | None = None,
    cfg: Settings | None = None,
) -> OutlineResult:
    cfg = cfg or get_settings()
    facts = facts or {}
    domain = detect_domain(
        " ".join(
            (facts.get(k).value if facts.get(k) else "")
            for k in ("project_name", "scope", "quality_standard")
        )
    )
    categories = DOMAIN_CATEGORIES[domain]

    # 1) 格式表单：总标题只作容器；投标函/声明函照录；其余按模板填
    required = derive_required_forms(forms)
    titles = [f.title for f in required]

    def _form_strategy(title: str) -> str:
        if is_container(title, titles):
            return "heading"
        return strategy_for_form(title)

    drafts: list[_Draft] = [
        _Draft(
            title=f.title,
            strategy=_form_strategy(f.title),
            source=f"format:p{f.page}" if f.page else "format",
            source_page=f.page,
            reason="招标文件投标文件格式章要求的表单",
            order=10 + i,
        )
        for i, f in enumerate(required)
    ]

    # 2) 评分项：先剔掉不可应答的程序行，再归类
    eligible = [s for s in scores if _respondable(s)]
    ignored = [s for s in scores if not _respondable(s)]

    by_cat: dict[str, list[ScoreItemBrief]] = {}
    price_items: list[ScoreItemBrief] = []
    for item in eligible:
        cat = classify(item.factor, item.standard, categories)
        if cat == "投标报价与清单":
            price_items.append(item)
            continue
        by_cat.setdefault(cat or "fallback", []).append(item)

    # 3) 资格与资信、技术/服务类，按当前项目类型（工程/服务/货物）的类别顺序
    for name, _ in categories:
        items = by_cat.get(name, [])
        if not items:
            continue
        strategy = "template" if name == "资格与资信" else "llm"
        drafts.append(
            _Draft(
                title=name,
                strategy=strategy,
                score_item_ids=[i.id for i in items],
                source="score",
                reason=f"覆盖 {len(items)} 条评分项",
                order=100,
            )
        )
    if "fallback" in by_cat:
        drafts.append(
            _Draft(
                title=FALLBACK_TITLE,
                strategy="llm",
                score_item_ids=[i.id for i in by_cat["fallback"]],
                source="score:fallback",
                reason="未能归类的评分项，统一在此应答",
                order=300,
            )
        )

    # 4) 报价（即使没有报价类评分项也保留：开标一览表是硬要求）
    #    格式章里已经给了「开标一览表」时直接复用它承载报价类评分项，
    #    不再另起内置报价章，免得标书里前后出现两张开标一览表。
    price_form = next(
        (
            d
            for d in drafts
            if d.source and d.source.startswith("format") and _is_price_form_title(d.title)
        ),
        None,
    )
    if price_form is not None:
        price_form.score_item_ids = [*price_form.score_item_ids, *(i.id for i in price_items)]
    else:
        drafts.append(
            _Draft(
                title=PRICE_TITLE,
                strategy="template",
                score_item_ids=[i.id for i in price_items],
                source="builtin:price",
                reason="开标一览表与分项报价表，必填",
                order=200,
            )
        )

    # 5) 资格与资信保底：招标文件没给资格评分项时也要有这一章
    if not any(d.title == QUALIFICATION_TITLE for d in drafts) and not by_cat.get("资格与资信"):
        drafts.append(
            _Draft(
                title=QUALIFICATION_TITLE,
                strategy="template",
                source="builtin:qualification",
                reason="资格证明文件是准入材料",
                order=90,
            )
        )

    drafts = _cap(drafts, cfg)
    sections, mapping = _finalize(drafts, cfg)

    return OutlineResult(
        sections=sections,
        mapping=mapping,
        stats={
            "sections": len(sections),
            "score_items": len(scores),
            "eligible": len(eligible),
            "ignored": len(ignored),
            "mapped": len(mapping),
            "forms": len([s for s in sections if s.source and s.source.startswith("format")]),
            "llm_sections": len([s for s in sections if s.strategy == "llm"]),
            "quoted_sections": len([s for s in sections if s.strategy == "quoted"]),
            "mapping_rate": (len(mapping) / len(eligible)) if eligible else 1.0,
        },
        domain=domain,
    )


def _is_price_form_title(title: str) -> bool:
    """格式章里的报价一览表：「开标一览表」「开标（唱标）一览表」「报价一览表」等。"""
    compact = "".join(title.split())
    if any(k in compact for k in ("开标一览表", "报价一览表", "唱标一览表")):
        return True
    return "一览表" in compact and any(k in compact for k in ("开标", "唱标"))


def _cap(drafts: list[_Draft], cfg: Settings) -> list[_Draft]:
    """超上限时合并靠后的格式表单，绝不丢评分项章节。"""
    if len(drafts) <= cfg.outline_max_sections:
        return drafts
    form_drafts = [d for d in drafts if d.source and d.source.startswith("format")]
    others = [d for d in drafts if not (d.source and d.source.startswith("format"))]
    keep = max(cfg.outline_max_sections - len(others) - 1, 0)
    kept, dropped = form_drafts[:keep], form_drafts[keep:]
    if dropped:
        kept.append(
            _Draft(
                title=MERGE_TITLE,
                strategy="template",
                source="builtin:merge",
                reason=f"合并 {len(dropped)} 项格式表单，避免章节过碎",
                order=10 + len(kept),
            )
        )
    return kept + others


def _finalize(drafts: list[_Draft], cfg: Settings) -> tuple[list[OutlineSection], dict[int, int]]:
    ordered = sorted(enumerate(drafts), key=lambda p: (p[1].order, p[0]))
    sections: list[OutlineSection] = []
    mapping: dict[int, int] = {}
    for seq, (_, d) in enumerate(ordered, start=1):
        sections.append(
            OutlineSection(
                id=seq,
                seq=seq,
                title=d.title,
                strategy=d.strategy,  # type: ignore[arg-type]
                target_words=_words(d.strategy, cfg),
                score_item_ids=d.score_item_ids,
                source=d.source,
                source_page=d.source_page,
                reason=d.reason,
            )
        )
        for sid in d.score_item_ids:
            mapping[sid] = seq
    return sections, mapping

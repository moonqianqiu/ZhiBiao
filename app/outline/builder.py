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


def _norm_title(title: str) -> str:
    text = "".join(ch for ch in (title or "") if not ch.isspace() and ch not in "、，,。.：:；;（）()【】[]《》<>“”\"'—-_/")
    for prefix in ("格式一", "格式二", "格式三", "格式四", "格式五"):
        if text.startswith(prefix):
            text = text[len(prefix):]
    return text


_PLAN_TITLE_ALIASES = {
    "技术方案",
    "服务方案",
    "实施方案",
    "项目实施方案",
    "项目整体实施方案",
    "项目总体实施方案",
    "总体实施方案",
}


def _match_form_draft(factor: str, drafts: list[_Draft]) -> _Draft | None:
    """评分项与格式章节同名/包含时返回对应格式草稿。"""
    key = _norm_title(factor)
    if len(key) < 4:
        return None
    best: tuple[int, _Draft] | None = None
    for d in drafts:
        if d.strategy == "heading":
            continue
        form_key = _norm_title(d.title)
        if len(form_key) < 4:
            continue
        if key == form_key:
            return d
        if key in _PLAN_TITLE_ALIASES and form_key in _PLAN_TITLE_ALIASES:
            return d
        if key in form_key or form_key in key:
            score = len(form_key) if form_key in key else len(key)
            if best is None or score > best[0]:
                best = (score, d)
    return best[1] if best else None


def _find_narrative_host(name: str, drafts: list[_Draft]) -> _Draft | None:
    key = _norm_title(name)
    if len(key) < 4:
        return None
    for d in drafts:
        if d.strategy != "llm" or not (d.source and d.source.startswith("format")):
            continue
        form_key = _norm_title(d.title)
        if len(form_key) >= 4 and (form_key in key or key in form_key):
            return d
    return None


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

    def _form_strategy(f: FormItem) -> str:
        if is_container(f.title, titles):
            return "heading"
        return strategy_for_form(f.title, f.requirement)

    drafts: list[_Draft] = [
        _Draft(
            title=f.title,
            strategy=_form_strategy(f),
            source=f"format:p{f.page}" if f.page else "format",
            source_page=f.page,
            reason=(
                "招标文件格式章要求的自拟章节"
                if strategy_for_form(f.title, f.requirement) == "llm"
                else "招标文件投标文件格式章要求的表单"
            ),
            order=10 + i,
        )
        for i, f in enumerate(required)
    ]
    form_drafts = list(drafts)

    # 2) 评分项：先剔掉不可应答的程序行，再归类
    eligible = [s for s in scores if _respondable(s)]
    ignored = [s for s in scores if not _respondable(s)]

    by_cat: dict[str, list[ScoreItemBrief]] = {}
    price_items: list[ScoreItemBrief] = []
    for item in eligible:
        # 评分项名称与格式章节同名（如「项目实施方案」「质保措施及承诺」「应急预案」）时，
        # 直接挂到该章节上，不能另起一个泛化分类章节，否则格式章会留一个空模板。
        matched = _match_form_draft(item.factor, form_drafts)
        if matched is not None:
            matched.score_item_ids.append(item.id)
            continue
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
        # 自拟格式章节与评分分类高度重合（如格式章「施工组织设计」+ 分类「施工组织设计与技术方案」）
        # 时把评分项并入已有章节，避免同一主题写两遍。
        host = _find_narrative_host(name, drafts)
        if host is not None:
            host.score_item_ids.extend(i.id for i in items)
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
    form_drafts = [d for d in drafts if d.source and d.source.startswith("format") and d.strategy != "llm"]
    others = [d for d in drafts if not (d.source and d.source.startswith("format") and d.strategy != "llm")]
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

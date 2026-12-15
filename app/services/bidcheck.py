"""既有标书体检：把一份做好的 docx 拉进同一套 24 条规则。

口径：

- **不替代导出前的检查**。生成链路里的检查有台账、评分项、报价这些上下文；这里只有一份 docx，
  能查的（章节结构、名称/编号一致性、金额大小写、签字盖章、占位符、自损表述…）照常查，
  查不了的（必备章节清单、评分项映射、超限价…）如实记 `unverifiable` 并写原因，不硬猜。
- 选了对照的招标文件时，把那份的台账/评分/否决/报价/必备格式带进来，可查的规则随之变多。
- 只存结论与统计，**不存原文**：别人家的标书留在用户磁盘上。
"""

from __future__ import annotations

import re
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.checks.runner import run_checks
from app.core.models import BidDoc, Extraction, RejectItem, ScoreItem, Tender, TenderFact
from app.docx_in import read_docx
from app.outline.forms import FormItem, derive_required_forms
from app.rules._text import parse_money, squash
from app.rules.context import (
    CheckContext,
    FactView,
    PriceView,
    ScoreItemView,
    SectionView,
)

_TOTAL_RE = re.compile(r"(?:投标总价|投标报价|总报价|报价合计|合计金额)[^\d]{0,12}(\d[\d,，]*(?:\.\d+)?)\s*(亿元|万元|元|万|亿)")


def _sections_from_docx(doc) -> list[SectionView]:
    """把 docx 章节转成规则看的章节视图。

    `strategy` 用 `quoted`（不做字数卡尺）：外部标书没有目标字数，也给不出“这章该写多少字”。
    唯一例外是**标题下什么都没有**的章——这种靠字数卡也能确认是空的，标成 `llm` 让 R02 报出来。
    """
    return [
        SectionView(
            id=s.seq,
            seq=s.seq,
            title=s.title,
            body=s.body,
            target_words=0,
            word_count=len(s.body),
            strategy="llm" if not s.body.strip() else "quoted",
        )
        for s in doc.sections
    ]


def _price_from_text(text: str) -> PriceView | None:
    m = _TOTAL_RE.search(text)
    if not m:
        return None
    amount = parse_money(f"{m.group(1)}{m.group(2)}")
    if amount is None or amount <= 0:
        return None
    return PriceView(total=str(amount))


def _tender_context(session: Session, tender_id: UUID) -> dict:
    """把关联招标文件里能带的东西带进来：台账、评分、否决、必备格式、报价。"""
    facts = {
        f.fact_key: FactView(
            key=f.fact_key, value=f.value or "", unit=f.unit, state=f.state or "ok", page=f.page
        )
        for f in session.scalars(select(TenderFact).where(TenderFact.tender_id == tender_id))
    }
    scores = [
        ScoreItemView(
            id=s.id,
            seq=s.seq,
            factor=s.factor,
            standard=s.standard or "",
            max_score=s.max_score,
            page=s.page,
        )
        for s in session.scalars(
            select(ScoreItem).where(ScoreItem.tender_id == tender_id).order_by(ScoreItem.seq)
        )
    ]
    rejects = [
        {
            "clause": r.clause,
            "kind": "reject",
            "stage": r.stage,
            "page": r.page,
            "source_quote": r.source_quote,
        }
        for r in session.scalars(select(RejectItem).where(RejectItem.tender_id == tender_id))
    ]
    required: list[str] = []
    row = session.scalars(
        select(Extraction).where(Extraction.tender_id == tender_id, Extraction.module == "format")
    ).first()
    if row and isinstance(row.raw, dict):
        forms = row.raw.get("formats") or []
        required = [
            f.title
            for f in derive_required_forms(
                [FormItem(title=str(x.get("title") or ""), page=x.get("page")) for x in forms if isinstance(x, dict)]
            )
        ]
    tender = session.get(Tender, tender_id)
    quote = ((tender.meta or {}).get("quote") if tender else None) or {}
    price = None
    if quote.get("total") or quote.get("items"):
        price = PriceView(total=str(quote.get("total") or "") or None, items=[str(x) for x in quote.get("items") or []])
    return {
        "facts": facts,
        "scores": scores,
        "rejects": rejects,
        "required": required,
        "price": price,
    }


def _map_scores_by_text(sections: list[SectionView], scores: list[ScoreItemView]) -> None:
    """把评分项按文字落到章节上。

    生成链路里这张映射表是显式存的（`score_item_ids`）；体检只有一份 docx，没有映射表，
    直接跑 R03 会把每条评分项都报成“没有对应章节”——那是缺元数据，不是缺内容。
    所以这里按“评分因素那几个字在章节标题或正文里出现过”补一份**近似**映射：
    宁可少报（找不到就仍报缺），也不把整份标书判成 19 条 must_fix。
    """
    for section in sections:
        text = squash(f"{section.title}\n{section.body}")
        if not text:
            continue
        for item in scores:
            key = squash(item.factor)
            if len(key) < 3:
                continue
            if key in text or (len(key) >= 5 and key[:4] in text):
                section.score_item_ids.append(item.id)


def check(
    session: Session,
    filename: str,
    data: bytes,
    tender_id: UUID | None = None,
) -> BidDoc:
    doc = read_docx(data)
    sections = _sections_from_docx(doc)
    full_text = "\n".join(s.title + "\n" + s.body for s in doc.sections)

    facts: dict = {}
    scores: list = []
    rejects: list = []
    required: list[str] = []
    price = _price_from_text(full_text)

    if tender_id is not None:
        ctx = _tender_context(session, tender_id)
        facts = ctx["facts"]
        scores = ctx["scores"]
        rejects = ctx["rejects"]
        required = ctx["required"]
        price = ctx["price"] or price

    _map_scores_by_text(sections, scores)

    context = CheckContext(
        facts=facts,
        sections=sections,
        score_items=scores,
        reject_items=rejects,
        required_sections=required,
        price=price,
    )
    report = run_checks(context)

    row = BidDoc(
        filename=filename,
        tender_id=tender_id,
        sections=len(doc.sections),
        chars=doc.chars,
        stats={
            **report.stats,
            "paragraphs": doc.paragraphs,
            "tables": doc.tables,
            "by_style": doc.by_style,
            "linked": tender_id is not None,
        },
        issues=[r.model_dump(mode="json") for r in report.results],
    )
    session.add(row)
    session.flush()
    return row
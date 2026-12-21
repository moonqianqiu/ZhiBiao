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
from collections import Counter
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.checks.runner import run_checks
from app.config import get_settings
from app.core.models import BidDoc, Extraction, RejectItem, ScoreItem, Tender, TenderFact
from app.docx_in import read_docx
from app.docx_in import pages
from app.export.soffice import judge_footer_numbers
from app.services import anonymity
from app.llm.embed import Embedder, EmbedUnavailable, cosine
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

    `strategy` 一律 `quoted`：外部标书没有目标字数，也给不出“这章该写多少字”，
    按字数卡只会把格式章、容器章（只作分组标题、正文在后面的章里）全判成过短。
    空章节不当缺陷判，只统计出来给页面提示——“只有标题”到底是分组还是漏写，只有人看得出来。
    """
    return [
        SectionView(
            id=s.seq,
            seq=s.seq,
            title=s.title,
            body=s.body,
            target_words=0,
            word_count=len(s.body),
            strategy="quoted",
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
            kind=s.kind or "score",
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
                [FormItem(title=str(x.get("title") or ""), page=x.get("page"), requirement=str(x.get("requirement") or "")) for x in forms if isinstance(x, dict)]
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


def _map_scores_by_text(
    sections: list[SectionView],
    scores: list[ScoreItemView],
    extra: dict | None = None,
    *,
    allow_ai_egress: bool = False,
) -> dict[int, str]:
    """把评分项按文字落到章节上。

    生成链路里这张映射表是显式存的（`score_item_ids`）；体检只有一份 docx，没有映射表，
    直接跑 R03 会把每条评分项都报成“没有对应章节”——那是缺元数据，不是缺内容。
    所以这里按文字补一份**近似**映射，两档：

    1. 评分因素整串出现在章节标题或正文里（或前 4 字命中）；
    2. 整串没命中时，把因素切成 2 字词块，命中 ≥2 块也算（“报价的唯一性” ↔ “报价…唯一”）。

    两档都落在字面上，改名换词就漏。所以再给一档**语义**：只在配了 `AI_API_KEY` 时启用，
    对仍然没落上的评分项算向量相似度。但这一档只写进 `suspects`（可疑，不写 score_item_ids）：
    在 S1/S2 的真实映射上 AUC 只有 0.73，0.62 阈值下召回 22/72 却误配 166/1446，
    拿来判“有章节”等于替用户宣布一个不成立的事实。R03 会把它降成“无法核验 + 指出相似章节”。
    免费模型调用失败就悄悄退回两档字面（`extra["r03_semantic"]` 记下这层跑没跑）。
    """
    for section in sections:
        text = squash(f"{section.title}\n{section.body}")
        if not text:
            continue
        for item in scores:
            if item.kind != "score":
                continue
            key = squash(item.factor)
            if len(key) < 3:
                continue
            if key in text or (len(key) >= 5 and key[:4] in text):
                section.score_item_ids.append(item.id)
                continue
            if _token_hits(key, text) >= 2:
                section.score_item_ids.append(item.id)

    return _suspect_scores_by_vector(sections, scores, extra, allow_ai_egress=allow_ai_egress)


def _suspect_scores_by_vector(
    sections: list[SectionView],
    scores: list[ScoreItemView],
    extra: dict | None,
    *,
    allow_ai_egress: bool,
) -> dict[int, str]:
    """语义这档只产出“疑似覆盖”的说明，绝不写 score_item_ids。

    要把握标书正文发到第三方，所以有两道门：部署级 `AI_ALLOW_TEXT_EGRESS`
    与本次上传时的显式勾选。少一道就只跑字面，`extra["r03_semantic"]` 记下原因。
    """
    mapped = {sid for s in sections for sid in s.score_item_ids}
    remaining = [item for item in scores if item.id not in mapped and item.kind == "score"]
    if extra is not None:
        extra.setdefault("r03_semantic", "skip")
    suspects: dict[int, str] = {}
    if not remaining or not sections:
        return suspects

    cfg = get_settings()
    if not (cfg.ai_allow_text_egress and allow_ai_egress):
        if extra is not None:
            extra["r03_semantic"] = "off"
        return suspects

    embedder = Embedder(cfg)
    if not embedder.available:
        if extra is not None:
            extra["r03_semantic"] = "no-key"
        return suspects

    try:
        vectors = embedder.encode(
            [squash(f"{s.title}\n{s.body}") or s.title for s in sections]
            + [squash(item.factor) for item in remaining]
        )
    except EmbedUnavailable as exc:
        if extra is not None:
            extra["r03_semantic"] = f"error: {exc}"
        return suspects

    section_vecs = vectors[: len(sections)]
    item_vecs = vectors[len(sections) :]
    threshold = get_settings().embed_threshold
    for item, ivec in zip(remaining, item_vecs):
        scored = sorted(
            ((cosine(ivec, svec), section) for section, svec in zip(sections, section_vecs)),
            key=lambda pair: pair[0],
            reverse=True,
        )
        if not scored or scored[0][0] < threshold:
            continue
        best, section = scored[0]
        suspects[item.id] = f"「{section.title}」语义相近（相似度 {best:.2f}）"

    if extra is not None:
        extra["r03_semantic"] = "on"
    return suspects


def _token_hits(key: str, text: str) -> int:
    """因素切 2 字词块，数命中几块（同一块只算一次）。"""
    seen: set[str] = set()
    hits = 0
    for i in range(len(key) - 1):
        token = key[i : i + 2]
        if token in seen:
            continue
        seen.add(token)
        if token in text:
            hits += 1
    return hits


def check(
    session: Session,
    filename: str,
    data: bytes,
    tender_id: UUID | None = None,
    *,
    allow_ai_egress: bool = False,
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

    extra: dict = {}
    suspects = _map_scores_by_text(sections, scores, extra, allow_ai_egress=allow_ai_egress) or {}

    page_map = pages.locate(data, [s.title for s in doc.sections])
    export_check = _export_check(page_map)
    seqs = [s.seq for s in doc.sections]
    sealed_ids = _sealed_sections(page_map, seqs)
    sealed_titles = [s.title for s, seq in zip(doc.sections, seqs) if seq in sealed_ids]

    context = CheckContext(
        facts=facts,
        sections=sections,
        score_items=scores,
        reject_items=rejects,
        required_sections=required,
        price=price,
        export_check=export_check,
        score_suspects=suspects,
        sealed_section_ids=sealed_ids,
    )
    report = run_checks(context)
    anonymity_report = anonymity.scan_docx(data, company_names=anonymity.company_names(session))

    issues = [r.model_dump(mode="json") for r in report.results]
    _attach_pages(issues, page_map, [s.seq for s in doc.sections])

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
            **extra,
            "empty_sections": [s.title for s in doc.sections if not s.body.strip()],
            "pages": page_map.page_count or None,
            "page_source": page_map.source if not page_map.error else None,
            "section_pages": [
                {"seq": s.seq, "title": s.title, "page": page}
                for s, page in zip(doc.sections, page_map.labels)
            ],
            "page_note": page_map.error,
            "render_cache": page_map.render_cache if not page_map.error else None,
            "seal_pages": page_map.seal_pages or None,
            "sealed_sections": sealed_titles,
            "seal_note": page_map.seal_note,
            "anonymity": anonymity_report,
        },
        issues=issues,
    )
    session.add(row)
    session.flush()
    return row


def _export_check(page_map) -> dict | None:
    """把渲染时的页脚扫描结果交给 R19。

    生成链路要等导出并勾选「核对页码」才有这份证据；体检本来就是拿别人做好的稿子，
    渲出 PDF 就能直接扫，所以渲染成功即视为“核对过”，`at` 记这次体检的时间。
    渲染失败就返回 None，R19 回到“无法核验”，不冒充通过。
    """
    if page_map.error or not page_map.footer:
        return None
    scan = judge_footer_numbers(page_map.footer, page_map.page_count)
    return {
        **scan,
        "at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "source": "bidcheck",
    }


def _sealed_sections(page_map, seqs: list[int]) -> list[int]:
    """哪个章节的页面里检出了红章。

    两处讲究：

    - 用 PDF 页序（`pages` 而不是 `labels`）：印章检测是在渲出的 PDF 上做的，跟页脚印的页码无关；
    - 用**章节页区间**（本章起始页 ~ 下一章起始页前一页）而不是只看起始页：落款盖章大多在章尾。
      区间为空（两章挤在同一页）时不认，宁可多报一条“未落实”，也不替没章的那章解围。
    """
    sealed = set(page_map.seal_pages or [])
    starts = list(page_map.pages or [])
    if not sealed or not starts:
        return []

    per_page = Counter(p for p in starts if p)
    out: list[int] = []
    for index, (seq, start) in enumerate(zip(seqs, starts)):
        if not start:
            continue
        later = next((p for p in starts[index + 1 :] if p and p >= start), None)
        end = (later - 1) if later else (page_map.page_count or start)
        if end < start:
            continue
        # 区间里那页没挤着好几章，才认这枚章是它的（0 个起始页 = 章中间的页，正常）
        if any(start <= page <= end and per_page.get(page, 0) <= 1 for page in sealed):
            out.append(seq)
    return out


def _attach_pages(issues: list[dict], page_map, seqs: list[int]) -> None:
    """把章节号翻成页码：`bid_pages` 给页面显示“第几页”。

    规则里的 `page` 是**招标文件**的页码（R03 之类引的是评分表位置），跟标书自己的页
    不是一回事，所以另起一个字段，不覆盖原值。
    """
    by_seq = dict(zip(seqs, page_map.labels))
    for issue in issues:
        ids: list[int] = []
        if issue.get("section_id"):
            ids.append(issue["section_id"])
        for loc in issue.get("locations") or []:
            if isinstance(loc, dict) and loc.get("section_id"):
                ids.append(loc["section_id"])
        found = sorted({p for p in (by_seq.get(i) for i in ids) if p})
        if found:
            issue["bid_pages"] = found
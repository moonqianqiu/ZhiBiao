"""落库：把各阶段的 JSON 结果写进 PostgreSQL。

按文件名做幂等：同一个招标文件重复 load 会先清掉旧数据再重写，方便反复跑。
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.models import (
    DocSection,
    Extraction,
    Issue,
    Page,
    RejectItem,
    RewriteSuggestion,
    Run,
    ScoreItem,
    Section,
    SectionRevision,
    Tender,
    TenderFact,
)


def upsert_tender(session: Session, filename: str, page_count: int, meta: dict[str, Any]) -> Tender:
    tender = session.scalar(select(Tender).where(Tender.filename == filename))
    if tender is None:
        tender = Tender(filename=filename, page_count=page_count, meta=meta, status="parsed")
        session.add(tender)
        session.flush()
        return tender

    for model in (Page, DocSection, Extraction, TenderFact, ScoreItem, RejectItem, Issue):
        session.execute(delete(model).where(model.tender_id == tender.id))
    session.execute(delete(SectionRevision).where(SectionRevision.tender_id == tender.id))
    session.execute(delete(Section).where(Section.tender_id == tender.id))
    tender.page_count = page_count
    tender.meta = {**(tender.meta or {}), **meta}
    tender.status = "parsed"
    return tender


def reset_pipeline(session: Session, tender_id: UUID) -> None:
    """重跑某个招标文件前清掉全部阶段产物，保留 tender 本身（id 不变）。"""
    for model in (Page, DocSection, Extraction, TenderFact, ScoreItem, RejectItem, Issue, RewriteSuggestion, SectionRevision, Section, Run):
        session.execute(delete(model).where(model.tender_id == tender_id))
    session.flush()


def store_parse(session: Session, tender_id: UUID, parsed: dict[str, Any]) -> tuple[int, int]:
    pages = parsed.get("pages") or []
    for page in pages:
        session.add(
            Page(
                tender_id=tender_id,
                page_no=page["page_no"],
                text=page.get("text") or "",
                tables=[{"rows": t.get("rows", [])} for t in page.get("tables") or []],
            )
        )
    sections = parsed.get("sections") or []
    for sec in sections:
        session.add(
            DocSection(
                tender_id=tender_id,
                seq=sec["seq"],
                level=sec.get("level", 1),
                title=sec["title"],
                start_page=sec["start_page"],
                end_page=sec["end_page"],
                detect_by=sec.get("detect_by") or "regex",
            )
        )
    session.flush()
    return len(pages), len(sections)


def store_extraction(session: Session, tender_id: UUID, extraction: dict[str, Any]) -> dict[str, int]:
    facts = extraction.get("facts") or []
    scores = extraction.get("scores") or []
    rejects = extraction.get("rejects") or []
    formats = extraction.get("formats") or []

    for f in facts:
        session.add(
            TenderFact(
                tender_id=tender_id,
                fact_key=f["fact_key"],
                value=str(f.get("value") or ""),
                unit=f.get("unit"),
                page=f.get("page"),
                source_quote=f.get("source_quote"),
                state=f.get("state") or "ok",
            )
        )
    for i, s in enumerate(scores, start=1):
        session.add(
            ScoreItem(
                tender_id=tender_id,
                seq=s.get("seq") or i,
                kind=s.get("kind") or "score",
                factor=s["factor"],
                standard=s.get("standard") or "",
                max_score=s.get("max_score"),
                page=s.get("page"),
            )
        )
    for r in rejects:
        session.add(
            RejectItem(
                tender_id=tender_id,
                clause=r["clause"],
                stage=r.get("stage") or "evaluation",
                page=r.get("page"),
                source_quote=r.get("source_quote"),
            )
        )
    session.add(
        Extraction(
            tender_id=tender_id,
            module="all",
            raw=extraction,
            state="done",
        )
    )
    session.flush()
    return {"facts": len(facts), "scores": len(scores), "rejects": len(rejects), "formats": len(formats)}


def store_generation(session: Session, tender_id: UUID, gen: dict[str, Any]) -> int:
    sections = gen.get("sections") or []
    for sec in sections:
        session.add(
            Section(
                tender_id=tender_id,
                seq=sec["seq"],
                title=sec["title"],
                strategy=sec.get("strategy") or "llm",
                target_words=int(sec.get("target_words") or 0),
                body=sec.get("body") or "",
                source_tag=sec.get("source_tag"),
                word_count=int(sec.get("word_count") or 0),
                blocking_issues=sec.get("warnings") or [],
                blocks=sec.get("blocks") or [],
                citations=sec.get("citations") or [],
            )
        )
    session.flush()
    return len(sections)


def _map_locations(
    raw: list[dict[str, Any]] | None, section_map: dict[int, int] | None
) -> list[dict[str, Any]] | None:
    """把规则里的 outline 章节 id 换成库里的 sections.id。

    没有映射表（CLI 直接 load）时整组丢掉：宁可少一个链接，也不给一个指错章节的 id。
    """
    if not raw or not section_map:
        return None
    mapped: list[dict[str, Any]] = []
    for loc in raw:
        db_id = section_map.get(loc.get("section_id"))
        if db_id is None:
            continue
        mapped.append({"section_id": db_id, "hint": loc.get("hint") or ""})
    return mapped or None


def store_issues(
    session: Session,
    tender_id: UUID,
    report: dict[str, Any],
    section_map: dict[int, int] | None = None,
) -> int:
    results = report.get("results") or []
    for r in results:
        outline_id = r.get("section_id")
        db_id = (section_map or {}).get(outline_id) if outline_id is not None else None
        session.add(
            Issue(
                tender_id=tender_id,
                section_id=db_id,
                rule_id=r["rule_id"],
                state=r["state"],
                severity=r.get("severity") or "major",
                page=r.get("page"),
                quote=r.get("quote"),
                message=r.get("message") or "",
                suggestion=r.get("suggestion"),
                reason=r.get("reason"),
                locations=_map_locations(r.get("locations"), section_map),
            )
        )
    session.flush()
    return len(results)

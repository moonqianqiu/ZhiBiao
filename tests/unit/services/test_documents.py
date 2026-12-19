"""项目附件与澄清答疑对账：解析入库、去重、删除保护与三态比较。"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pymupdf
import pytest
from sqlalchemy import select

from app.config import get_settings
from app.core.db import SessionLocal
from app.core.models import (
    DocumentPage,
    DocumentSection,
    Page,
    Tender,
    TenderDocument,
    TenderFact,
)
from app.services import clarify, documents


def _make_pdf(path, lines: list[str]) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()
    page = doc.new_page()
    y = 72
    for line in lines:
        page.insert_text((72, y), line, fontname="china-s", fontsize=12)
        y += 22
    doc.save(str(path))
    doc.close()
    return path.read_bytes()


@pytest.fixture()
def cfg(tmp_path):
    return get_settings().model_copy(update={"upload_dir": tmp_path / "uploads"})


@pytest.fixture()
def tender():
    with SessionLocal() as session, session.begin():
        row = Tender(filename=f"附件测试_{uuid4().hex[:8]}.pdf", status="parsed", meta={})
        session.add(row)
        session.flush()
        tender_id = row.id
    try:
        yield tender_id
    finally:
        with SessionLocal() as session, session.begin():
            row = session.get(Tender, tender_id)
            if row is not None:
                for doc in session.scalars(
                    select(TenderDocument).where(TenderDocument.tender_id == tender_id)
                ).all():
                    session.execute(
                        DocumentPage.__table__.delete().where(DocumentPage.document_id == doc.id)
                    )
                    session.execute(
                        DocumentSection.__table__.delete().where(
                            DocumentSection.document_id == doc.id
                        )
                    )
                    session.delete(doc)
                session.execute(
                    TenderFact.__table__.delete().where(TenderFact.tender_id == tender_id)
                )
                session.execute(Page.__table__.delete().where(Page.tender_id == tender_id))
                session.delete(row)


def test_parse_date_and_amount() -> None:
    assert clarify.parse_date("2026年12月23日 09:30") == ("2026-12-23", "09:30")
    assert clarify.parse_date("2026-12-25") == ("2026-12-25", None)
    assert clarify.parse_date("2026/1/5 9:00")[0] == "2026-01-05"
    assert clarify.parse_date("没有日期") is None
    assert clarify.parse_amount("最高限价 120 万元") == Decimal(1200000)
    assert clarify.parse_amount("1,200,000元") == Decimal(1200000)
    assert clarify.parse_amount("1.2 亿元") == Decimal(120000000)
    assert clarify.parse_amount("无") is None


def test_extract_candidates_prefers_change_words() -> None:
    text = "\n".join(
        [
            "一、投标截止时间",
            "原投标截止时间为 2026年12月23日 09:30，现变更为 2026年12月25日 09:30。",
            "二、最高限价：120 万元",
            "三、联系人：张工",
        ]
    )
    found = {c.fact_key: c for c in clarify.extract_candidates(text, page=1)}
    assert "deadline" in found
    assert "2026年12月25日" in found["deadline"].value
    assert found["price_cap"].value.startswith("120")
    assert "contact" not in found


def test_extract_skips_question_lines() -> None:
    text = "问题 1：项目编号是否变更？\n答复：项目编号：HC 招【2026】690/01，保持不变。\n"
    found = {c.fact_key: c for c in clarify.extract_candidates(text, page=1)}
    assert "project_code" in found
    assert found["project_code"].value.startswith("HC")
    assert "是否" not in found["project_code"].value


def test_compare_fact_states() -> None:
    state, _ = clarify.compare_fact("deadline", "2026年12月23日 09:30", "2026年12月25日 09:30")
    assert state == "conflict"
    state, _ = clarify.compare_fact("deadline", "2026年12月23日 09:30", "2026-12-23 09:30")
    assert state == "consistent"
    state, _ = clarify.compare_fact("deadline", "2026年12月23日 09:30", "2026年12月23日 14:00")
    assert state == "conflict"
    state, _ = clarify.compare_fact("price_cap", "120万元", "1200000 元")
    assert state == "consistent"
    state, _ = clarify.compare_fact("price_cap", "120万元", "150万元")
    assert state == "conflict"
    state, _ = clarify.compare_fact("project_code", "", "ZB-2026-001")
    assert state == "unverifiable"
    state, _ = clarify.compare_fact("project_name", "智慧校园建设项目", "智慧校园建设项目（二次）")
    assert state == "consistent"


def test_add_document_parse_and_delete(cfg, tender) -> None:
    data = _make_pdf(cfg.upload_dir / "tmp.pdf", ["投标截止时间：2026年12月25日 09:30", "项目编号：ZB-2026-001"])
    with SessionLocal() as session, session.begin():
        tender_row = session.get(Tender, tender)
        doc = documents.add_document(
            session,
            tender_row,
            filename="澄清通知.pdf",
            data=data,
            doc_type="clarification",
            cfg=cfg,
        )
        doc_id = doc.id
        assert doc.page_count == 1
        assert doc.text_chars > 0
        assert doc.status == "parsed"

    with SessionLocal() as session:
        pages = documents.document_pages(session, doc_id)
        assert pages and "2026年12月25日" in pages[0].text
        assert documents.document_page_text(session, doc_id, 1).startswith("投标截止时间")
        # 同一份文件重复上传要拦住
        with pytest.raises(documents.DocumentExists):
            documents.add_document(
                session,
                session.get(Tender, tender),
                filename="澄清通知-副本.pdf",
                data=data,
                doc_type="clarification",
                cfg=cfg,
            )

    with SessionLocal() as session, session.begin():
        doc = session.get(TenderDocument, doc_id)
        path = Path(doc.pdf_path)
        assert path.is_file()
        documents.delete_document(session, doc, cfg=cfg)
    assert not path.exists()
    with SessionLocal() as session:
        assert session.get(TenderDocument, doc_id) is None
        assert session.scalar(
            select(DocumentPage).where(DocumentPage.document_id == doc_id)
        ) is None


def test_main_document_is_protected(cfg, tender) -> None:
    with SessionLocal() as session, session.begin():
        doc = TenderDocument(
            tender_id=tender,
            filename="主文件.pdf",
            doc_type="main",
            sha256=uuid4().hex,
            pdf_path=str(cfg.upload_dir / "main.pdf"),
        )
        session.add(doc)
        session.flush()
        with pytest.raises(documents.DocumentError):
            documents.delete_document(session, doc, cfg=cfg)


def test_build_consistency_reports_states(tender) -> None:
    with SessionLocal() as session, session.begin():
        session.add(
            TenderFact(
                tender_id=tender,
                fact_key="deadline",
                value="2026年12月23日 09:30",
                page=6,
            )
        )
        session.add(TenderFact(tender_id=tender, fact_key="price_cap", value="120万元", page=8))
        doc = TenderDocument(
            tender_id=tender,
            filename="答疑第1号.pdf",
            doc_type="qa",
            sha256=uuid4().hex,
            pdf_path="",
            page_count=1,
            status="parsed",
        )
        session.add(doc)
        session.flush()
        session.add(
            DocumentPage(
                document_id=doc.id,
                page_no=1,
                text="投标截止时间：2026年12月25日 09:30\n最高限价：120万元\n项目名称：智慧校园项目\n",
            )
        )
        session.flush()

    with SessionLocal() as session:
        result = clarify.build_consistency(session, tender)
    states = {(i["fact_key"], i["state"]) for i in result["items"]}
    assert ("deadline", "conflict") in states
    assert ("price_cap", "consistent") in states
    assert ("project_name", "unverifiable") in states
    assert result["summary"]["conflict"] == 1
    assert result["documents"][0]["filename"] == "答疑第1号.pdf"


def test_build_consistency_merges_same_field(tender) -> None:
    """两份附件都提到同一字段时合并成一条：冲突优先，来源并列。"""
    with SessionLocal() as session, session.begin():
        session.add(TenderFact(tender_id=tender, fact_key="project_code", value="ZB-2026-001", page=1))
        session.add(TenderFact(tender_id=tender, fact_key="price_cap", value="120万元", page=8))
        first = TenderDocument(
            tender_id=tender,
            filename="澄清第1号.pdf",
            doc_type="clarification",
            sha256=uuid4().hex,
            pdf_path="",
            page_count=1,
            status="parsed",
        )
        second = TenderDocument(
            tender_id=tender,
            filename="答疑第1号.pdf",
            doc_type="qa",
            sha256=uuid4().hex,
            pdf_path="",
            page_count=1,
            status="parsed",
        )
        session.add_all([first, second])
        session.flush()
        session.add(
            DocumentPage(
                document_id=first.id,
                page_no=1,
                text="项目编号：ZB-2026-001\n最高限价：150万元\n",
            )
        )
        session.add(
            DocumentPage(
                document_id=second.id,
                page_no=1,
                text="项目编号：ZB-2026-001\n最高限价：120万元\n",
            )
        )
        session.flush()

    with SessionLocal() as session:
        result = clarify.build_consistency(session, tender)
    by_key = {item["fact_key"]: item for item in result["items"]}
    assert len(by_key) == len(result["items"]) == 2

    code = by_key["project_code"]
    assert code["state"] == "consistent"
    assert len(code["sources"]) == 2
    assert {s["document_name"] for s in code["sources"]} == {"澄清第1号.pdf", "答疑第1号.pdf"}

    cap = by_key["price_cap"]
    assert cap["state"] == "conflict"  # 冲突压过一致
    assert cap["doc_value"] == "150万元"
    assert {s["state"] for s in cap["sources"]} == {"conflict", "consistent"}
    assert result["summary"] == {"conflict": 1, "consistent": 1, "unverifiable": 0}


def test_main_document_text_chars_from_pages(cfg, tender) -> None:
    with SessionLocal() as session, session.begin():
        row = session.get(Tender, tender)
        pdf = cfg.upload_dir / "main.pdf"
        _make_pdf(pdf, ["招标公告"])
        row.meta = {"pdf_path": str(pdf)}
        row.page_count = 1
        session.add(Page(tender_id=tender, page_no=1, text="  招标公告正文  "))

    with SessionLocal() as session, session.begin():
        doc = documents.ensure_main_document(session, session.get(Tender, tender), cfg=cfg)
        assert doc is not None
        assert doc.text_chars == len("招标公告正文")
        # 模拟老记录没带字数：清零后再调一次会自动回填
        doc.text_chars = 0
        session.flush()

    with SessionLocal() as session, session.begin():
        again = documents.ensure_main_document(session, session.get(Tender, tender), cfg=cfg)
        assert again is not None
        assert again.text_chars == len("招标公告正文")
"""标书体检服务：真 PG，造一份 docx 看 24 条规则在“只有文档”和“对照招标文件”两种口径下的结论。"""

from __future__ import annotations

from io import BytesIO
from uuid import uuid4

import pytest
from docx import Document

from app.core.db import SessionLocal
from app.core.models import BidDoc, ScoreItem, Tender, TenderFact
from app.docx_in import pages as docx_pages
from app.services import bidcheck


def _fake_map(titles, footer=None):
    """假 PageMap：页码按顺序发，页脚默认“封面不编号、正文从 1 起”。"""
    n = len(titles)
    return docx_pages.PageMap(
        page_count=max(n, 1),
        labels=list(range(1, n + 1)),
        pages=list(range(1, n + 1)),
        footer=footer if footer is not None else [None] + list(range(1, max(n, 1))),
        source="footer",
    )


@pytest.fixture(autouse=True)
def fake_page_map(monkeypatch):
    """单测不渲染 PDF：LibreOffice 一次要 20 秒，CI 上也没装。页码逻辑另有单测。"""

    def _locate(docx_bytes, titles, **kwargs):
        return _fake_map(titles)

    monkeypatch.setattr(bidcheck.pages, "locate", _locate)


def _docx_bytes(build) -> bytes:
    doc = Document()
    build(doc)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _bid_doc() -> bytes:
    """一份有真问题的小标书：空章节、占位符、缺项目名称。"""

    def build(doc):
        doc.add_heading("第一章 投标函", level=1)
        doc.add_paragraph("我方参加本项目投标，投标总价为 3000000 元（大写：叁百万元整）。")
        doc.add_heading("第二章 技术方案", level=1)
        doc.add_heading("第三章 服务承诺", level=1)
        doc.add_paragraph("服务响应时间：＿＿ 小时。")

    return _docx_bytes(build)


@pytest.fixture()
def session():
    try:
        s = SessionLocal()
    except Exception as exc:  # noqa: BLE001 - 没起 PG 时跳过
        pytest.skip(f"PostgreSQL 不可用：{exc}")
    created: list = []
    tenders: list = []
    try:
        yield s, created, tenders
    finally:
        s.rollback()
        for row in reversed(created):
            try:
                s.delete(row)
                s.commit()
            except Exception:  # noqa: BLE001
                s.rollback()
        # 招标文件身上挂着台账/评分，先清子表再删主表，免得留下测试垃圾
        for tender in reversed(tenders):
            try:
                s.query(TenderFact).filter(TenderFact.tender_id == tender.id).delete()
                s.query(ScoreItem).filter(ScoreItem.tender_id == tender.id).delete()
                s.query(BidDoc).filter(BidDoc.tender_id == tender.id).delete()
                s.delete(tender)
                s.commit()
            except Exception:  # noqa: BLE001
                s.rollback()
        s.close()


def test_unlinked_runs_all_24_rules(session) -> None:
    s, created, tenders = session

    row = bidcheck.check(s, "别人做的标书.docx", _bid_doc())
    created.append(row)
    s.commit()

    assert row.sections == 3
    assert row.chars > 0
    assert len(row.issues) == 24, "24 条规则一条都不能少"
    stats = row.stats
    assert stats["checks"] == 24
    assert stats["pass"] + stats["must_fix"] + stats["unverifiable"] == 24
    assert stats["linked"] is False
    assert stats["by_style"] is True

    by_rule = {i["rule_id"]: i for i in row.issues if i["state"] != "pass"}
    assert by_rule["R24"]["state"] == "must_fix", "＿＿ 占位符要被抓出来"
    assert by_rule["R01"]["state"] == "unverifiable", "没对照招标文件时，必备章节无从判定"
    # 空章节不判缺陷（容器章同样是空的），只统计出来给页面提示
    assert "R02" not in by_rule, "容器章不能被判成空章"
    assert stats["empty_sections"] == ["第二章 技术方案"]


def test_r19_uses_rendered_footer(session) -> None:
    """页脚“封面不编号、正文从 1 起连续”时，R19 由无法核验变成通过。"""
    s, created, tenders = session

    row = bidcheck.check(s, "体检.docx", _bid_doc())
    created.append(row)
    s.commit()

    r19 = next(i for i in row.issues if i["rule_id"] == "R19")
    assert r19["state"] == "pass", r19.get("reason") or r19["message"]


def test_r19_flags_page_number_jump(session, monkeypatch) -> None:
    def _locate(docx_bytes, titles, **kwargs):
        return _fake_map(titles, footer=[None, 1, 2, 2])

    monkeypatch.setattr(bidcheck.pages, "locate", _locate)
    s, created, tenders = session

    row = bidcheck.check(s, "体检.docx", _bid_doc())
    created.append(row)
    s.commit()

    r19 = next(i for i in row.issues if i["rule_id"] == "R19")
    assert r19["state"] == "must_fix"
    assert "页码" in r19["message"]


def test_linked_brings_tender_facts(session) -> None:
    s, created, tenders = session
    tender = Tender(filename=f"test_bidcheck_{uuid4().hex}.pdf", status="extracted", meta={})
    s.add(tender)
    s.flush()
    tenders.append(tender)
    s.add(
        TenderFact(
            tender_id=tender.id,
            fact_key="price_cap",
            value="3000000",
            unit="元",
            page=3,
            source_quote="最高投标限价 300 万元",
            state="ok",
        )
    )
    s.add(
        ScoreItem(
            tender_id=tender.id,
            seq=1,
            factor="报价唯一性",
            standard="只能有一个有效报价",
            max_score=5,
            page=9,
        )
    )
    s.commit()

    row = bidcheck.check(s, "别人做的标书.docx", _bid_doc(), tender.id)
    created.append(row)
    s.commit()

    assert row.tender_id == tender.id
    assert row.stats["linked"] is True
    by_rule = {i["rule_id"]: i for i in row.issues}
    # 有了限价，R15 从“无法判定”变成可判（本标书 300 万 = 限价，不超）
    assert by_rule["R15"]["state"] == "pass"
    # 评分项“报价唯一性”在正文里找不到 → 如实报缺
    r03 = [i for i in row.issues if i["rule_id"] == "R03" and i["state"] == "must_fix"]
    assert any("报价唯一性" in i["message"] for i in r03)


def test_score_mapping_matches_by_text(session) -> None:
    """只按字面补映射：正文里没有的评分项仍要报缺，不能全放过。"""

    def build(doc):
        doc.add_heading("第一章 商务应答", level=1)
        doc.add_paragraph("我方承诺报价唯一，不存在两个报价。")

    s, created, tenders = session
    tender = Tender(filename=f"test_bidcheck_{uuid4().hex}.pdf", status="extracted", meta={})
    s.add(tender)
    s.flush()
    tenders.append(tender)
    s.add_all(
        [
            ScoreItem(tender_id=tender.id, seq=1, factor="报价唯一性", standard="", max_score=5, page=9),
            ScoreItem(tender_id=tender.id, seq=2, factor="类似项目业绩", standard="", max_score=5, page=9),
        ]
    )
    s.commit()

    row = bidcheck.check(s, "体检.docx", _docx_bytes(build), tender.id)
    created.append(row)
    s.commit()

    messages = [i["message"] for i in row.issues if i["rule_id"] == "R03" and i["state"] == "must_fix"]
    assert not any("报价唯一性" in m for m in messages)
    assert any("类似项目业绩" in m for m in messages)


def test_score_mapping_by_token_overlap(session) -> None:
    """整串没命中时按 2 字词块兜一层：换词表达也能认出来，但仍要有实质重合。"""

    def build(doc):
        doc.add_heading("第一章 报价说明", level=1)
        doc.add_paragraph("本项目只有一个报价，具有唯一性。")

    s, created, tenders = session
    tender = Tender(filename=f"test_bidcheck_{uuid4().hex}.pdf", status="extracted", meta={})
    s.add(tender)
    s.flush()
    tenders.append(tender)
    s.add_all(
        [
            ScoreItem(tender_id=tender.id, seq=1, factor="报价的唯一性", standard="", max_score=5, page=9),
            ScoreItem(tender_id=tender.id, seq=2, factor="售后服务体系", standard="", max_score=5, page=9),
        ]
    )
    s.commit()

    row = bidcheck.check(s, "体检.docx", _docx_bytes(build), tender.id)
    created.append(row)
    s.commit()

    messages = [i["message"] for i in row.issues if i["rule_id"] == "R03" and i["state"] == "must_fix"]
    assert not any("报价的唯一性" in m for m in messages), "报价+唯一 两处重合应算命中"
    assert any("售后服务体系" in m for m in messages), "毫无重合的评分项仍要报缺"


def test_score_mapping_by_vector_marks_suspect(session, monkeypatch) -> None:
    """字面两档都落不上时，配了向量模型只标“疑似”：R03 降为无法核验，不判通过。"""

    def build(doc):
        doc.add_heading("第一章 投标函", level=1)
        doc.add_paragraph("我方参加本项目投标。")
        doc.add_heading("第二章 质量与维护", level=1)
        doc.add_paragraph("质量保证期内的维修与保养安排见附件。")

    class _FakeEmbedder:
        available = True

        def __init__(self, cfg=None) -> None:
            pass

        def encode(self, texts):
            return [[1.0, 0.0] if ("保障" in t or "维修" in t) else [0.0, 1.0] for t in texts]

    monkeypatch.setattr(bidcheck, "Embedder", _FakeEmbedder)
    s, created, tenders = session
    tender = Tender(filename=f"test_bidcheck_{uuid4().hex}.pdf", status="extracted", meta={})
    s.add(tender)
    s.flush()
    tenders.append(tender)
    s.add(ScoreItem(tender_id=tender.id, seq=1, factor="售后保障能力", standard="", max_score=5, page=9))
    s.commit()

    row = bidcheck.check(s, "体检.docx", _docx_bytes(build), tender.id, allow_ai_egress=True)
    created.append(row)
    s.commit()

    r03 = [i for i in row.issues if i["rule_id"] == "R03"]
    assert r03 and all(i["state"] == "unverifiable" for i in r03), "语义只能给疑似，不能给通过"
    assert "第二章" in (r03[0].get("reason") or "")
    assert row.stats["r03_semantic"] == "on"


def test_no_egress_without_consent(session, monkeypatch) -> None:
    """没勾选就不许把正文发出去：连向量都不调，统计里记“off”。"""

    class _BoomEmbedder:
        available = True

        def __init__(self, cfg=None) -> None:
            pass

        def encode(self, texts):  # pragma: no cover - 不该被调用
            raise AssertionError("未获同意时不得调用向量服务")

    monkeypatch.setattr(bidcheck, "Embedder", _BoomEmbedder)
    s, created, tenders = session
    tender = Tender(filename=f"test_bidcheck_{uuid4().hex}.pdf", status="extracted", meta={})
    s.add(tender)
    s.flush()
    tenders.append(tender)
    s.add(ScoreItem(tender_id=tender.id, seq=1, factor="售后保障能力", standard="", max_score=5, page=9))
    s.commit()

    row = bidcheck.check(s, "别人做的标书.docx", _bid_doc(), tender.id)
    created.append(row)
    s.commit()

    assert row.stats["r03_semantic"] == "off"
    messages = [i["message"] for i in row.issues if i["rule_id"] == "R03" and i["state"] == "must_fix"]
    assert any("售后保障能力" in m for m in messages)


def test_score_mapping_without_vector_keeps_literal(session, monkeypatch) -> None:
    """没配 key（或用坏了）时，语义这层不生效，口径与以前完全一致。"""

    class _OffEmbedder:
        available = False

        def __init__(self, cfg=None) -> None:
            pass

        def encode(self, texts):  # pragma: no cover - 不该被调用
            raise AssertionError("不该调用")

    monkeypatch.setattr(bidcheck, "Embedder", _OffEmbedder)
    s, created, tenders = session
    tender = Tender(filename=f"test_bidcheck_{uuid4().hex}.pdf", status="extracted", meta={})
    s.add(tender)
    s.flush()
    tenders.append(tender)
    s.add(ScoreItem(tender_id=tender.id, seq=1, factor="售后保障能力", standard="", max_score=5, page=9))
    s.commit()

    row = bidcheck.check(s, "别人做的标书.docx", _bid_doc(), tender.id)
    created.append(row)
    s.commit()

    messages = [i["message"] for i in row.issues if i["rule_id"] == "R03" and i["state"] == "must_fix"]
    assert any("售后保障能力" in m for m in messages)
    assert row.stats["r03_semantic"] == "off"


def test_sealed_page_clears_r21(session, monkeypatch) -> None:
    """第 2 页检出红章：第二章的“盖章：____”不再报未落实，统计里也能看到。"""

    def _locate(docx_bytes, titles, **kwargs):
        page_map = _fake_map(titles)
        page_map.seal_pages = [2]
        return page_map

    monkeypatch.setattr(bidcheck.pages, "locate", _locate)

    def build(doc):
        doc.add_heading("第一章 投标函", level=1)
        doc.add_paragraph("我方参加本项目投标。")
        doc.add_heading("第二章 签章页", level=1)
        doc.add_paragraph("投标人（盖章）：____")

    s, created, tenders = session
    row = bidcheck.check(s, "扫描件.docx", _docx_bytes(build))
    created.append(row)
    s.commit()

    r21 = next(i for i in row.issues if i["rule_id"] == "R21")
    assert r21["state"] == "pass", r21.get("message")
    assert row.stats["sealed_sections"] == ["第二章 签章页"]
    assert row.stats["seal_pages"] == [2]


def test_seal_at_chapter_tail_counts(session, monkeypatch) -> None:
    """章跨页、章在第二页末尾盖的：落在章页区间里就要算这一章的。"""

    def _locate(docx_bytes, titles, **kwargs):
        page_map = docx_pages.PageMap(
            page_count=3, labels=[1, 3], pages=[1, 3], footer=[None, 1, 2], source="footer"
        )
        page_map.seal_pages = [2]
        return page_map

    monkeypatch.setattr(bidcheck.pages, "locate", _locate)

    def build(doc):
        doc.add_heading("第一章 投标函", level=1)
        doc.add_paragraph("投标人（盖章）：____")
        doc.add_heading("第二章 技术方案", level=1)
        doc.add_paragraph("法定代表人（签字）：____")

    s, created, tenders = session
    row = bidcheck.check(s, "章尾盖章.docx", _docx_bytes(build))
    created.append(row)
    s.commit()

    assert row.stats["sealed_sections"] == ["第一章 投标函"]
    r21 = next(i for i in row.issues if i["rule_id"] == "R21")
    assert r21["state"] == "must_fix"
    assert "第二章" in r21["message"]


def test_seal_on_shared_page_does_not_clear(session, monkeypatch) -> None:
    """两章挤在同一页：章分不清是谁的，宁可报“未落实”，不能替人解围。"""

    def _locate(docx_bytes, titles, **kwargs):
        page_map = _fake_map(titles)
        page_map.pages = [1, 1]
        page_map.labels = [1, 1]
        page_map.page_count = 1
        page_map.seal_pages = [1]
        return page_map

    monkeypatch.setattr(bidcheck.pages, "locate", _locate)

    def build(doc):
        doc.add_heading("第一章 投标函", level=1)
        doc.add_paragraph("投标人（盖章）：____")
        doc.add_heading("第二章 承诺", level=1)
        doc.add_paragraph("我方承诺按期履约。")

    s, created, tenders = session
    row = bidcheck.check(s, "挤在一页.docx", _docx_bytes(build))
    created.append(row)
    s.commit()

    r21 = next(i for i in row.issues if i["rule_id"] == "R21")
    assert r21["state"] == "must_fix"
    assert row.stats["sealed_sections"] == []
    assert row.stats["seal_pages"] == [1], "检出了就照实记，只是不用来抵扣"


def test_issue_gets_bid_pages(session) -> None:
    s, created, tenders = session

    row = bidcheck.check(s, "体检.docx", _bid_doc())
    created.append(row)
    s.commit()

    assert row.stats["pages"] == 3
    assert [x["page"] for x in row.stats["section_pages"]] == [1, 2, 3]
    r24 = next(i for i in row.issues if i["rule_id"] == "R24")
    assert r24["bid_pages"] == [3], "占位符在第三章，页码要跟着章节走"


def test_page_render_failure_degrades(session, monkeypatch) -> None:
    """渲染失败（没装 LibreOffice / 超时）不能让体检失败，只能没有页码。"""

    def _boom(docx_bytes, titles, **kwargs):
        return docx_pages.PageMap(error="找不到 LibreOffice")

    monkeypatch.setattr(bidcheck.pages, "locate", _boom)
    s, created, tenders = session

    row = bidcheck.check(s, "体检.docx", _bid_doc())
    created.append(row)
    s.commit()

    assert row.stats["pages"] is None
    assert row.stats["page_note"] == "找不到 LibreOffice"
    assert all("bid_pages" not in i for i in row.issues)
    assert len(row.issues) == 24, "没有页码不影响 24 条结论"
    r19 = next(i for i in row.issues if i["rule_id"] == "R19")
    assert r19["state"] == "unverifiable", "没渲出来就不能冒充核对过页码"


def test_delete_bid_doc_keeps_disk_file(session, tmp_path) -> None:
    """删除只删库里的结论，磁盘上的原文件不动。"""
    s, created, tenders = session
    on_disk = tmp_path / "标书.docx"
    on_disk.write_bytes(_bid_doc())

    row = bidcheck.check(s, on_disk.name, on_disk.read_bytes())
    s.commit()
    doc_id = row.id

    s.delete(row)
    s.commit()

    assert s.get(BidDoc, doc_id) is None
    assert on_disk.exists(), "原文件不该被删"

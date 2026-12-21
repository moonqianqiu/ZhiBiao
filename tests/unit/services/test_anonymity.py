"""暗标元数据与内部重复检查的单元测试。"""

from __future__ import annotations

import zipfile
from io import BytesIO

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import RGBColor

from app.services.anonymity import (
    _apply_ignores,
    detect_bid_mode,
    find_duplicates,
    scan_docx,
)

DUP = (
    "本项目采用先进的智慧校园整体架构，覆盖教学、科研、管理与服务等多个业务场景，"
    "确保系统稳定可靠运行并满足招标文件全部技术与服务要求。"
)


def _make_docx() -> bytes:
    doc = Document()
    doc.core_properties.author = "张三"
    doc.core_properties.last_modified_by = "李四"
    doc.add_paragraph("某某科技有限公司 投标文件封面")
    doc.sections[0].header.paragraphs[0].text = "某某科技有限公司 页眉"
    doc.add_heading("技术方案", level=1)
    doc.add_paragraph(DUP)
    doc.add_paragraph(DUP)
    white = doc.add_paragraph()
    run = white.add_run("白色字体里的秘密内容")
    run.font.color.rgb = RGBColor(255, 255, 255)
    hidden_p = doc.add_paragraph()
    hidden_run = hidden_p.add_run("隐藏文字内容")
    rpr = hidden_run._r.get_or_add_rPr()
    rpr.append(OxmlElement("w:vanish"))
    rev_p = doc.add_paragraph()
    ins = OxmlElement("w:ins")
    ins.set(qn("w:id"), "1")
    ins.set(qn("w:author"), "测试")
    r = OxmlElement("w:r")
    t = OxmlElement("w:t")
    t.text = "修订插入的一段文字"
    r.append(t)
    ins.append(r)
    rev_p._p.append(ins)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _with_comment(data: bytes) -> bytes:
    out = BytesIO()
    with zipfile.ZipFile(BytesIO(data)) as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            zout.writestr(item, zin.read(item.filename))
        zout.writestr(
            "word/comments.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:comment w:id="1" w:author="王五" w:date="2026-12-18T10:00:00Z">'
            "<w:p><w:r><w:t>这条还没删</w:t></w:r></w:p>"
            "</w:comment></w:comments>",
        )
    return out.getvalue()


def _by_key(report: dict) -> dict:
    return {i["key"]: i for i in report["items"]}


def test_scan_detects_metadata_company_hidden_white_and_revisions() -> None:
    data = _with_comment(_make_docx())
    report = scan_docx(data, company_names=["某某科技有限公司"], bid_mode="dark")
    items = _by_key(report)

    assert items["core_author"]["risk"] == "high"
    assert "张三" in items["core_author"]["message"] and "李四" in items["core_author"]["message"]
    assert items["company_name"]["risk"] == "high"
    assert any("封面" in loc["where"] for loc in items["company_name"]["locations"])
    assert items["header_footer_identity"]["risk"] == "high"
    assert any(loc["where"] == "页眉" for loc in items["header_footer_identity"]["locations"])
    assert items["hidden_text"]["risk"] == "high"
    assert items["hidden_text"]["count"] >= 1
    assert items["white_text"]["risk"] == "high"
    assert items["white_text"]["count"] >= 1
    assert items["comments"]["risk"] == "medium"
    assert items["comments"]["count"] == 1
    assert items["revisions"]["risk"] == "medium"
    assert items["revisions"]["count"] >= 1


def test_scan_finds_exact_duplicate_paragraphs_in_same_doc() -> None:
    report = scan_docx(_make_docx(), company_names=[])
    assert report["stats"]["duplicate_groups"] >= 1
    exact = [g for g in report["duplicates"] if g["kind"] == "exact"]
    assert exact
    assert exact[0]["count"] == 2
    assert exact[0]["locations"][0]["where"] != exact[0]["locations"][1]["where"] or exact[0]["locations"]


def test_find_duplicates_reports_similar_but_not_short_paragraphs() -> None:
    a = "投标人应建立完善的项目实施质量管理体系，明确各阶段责任人，确保交付成果满足合同约定并顺利通过验收。"
    b = "投标人应建立完善的项目实施质量管理体系，明确各阶段责任人，保证交付成果满足合同约定并顺利通过验收。"
    entries = [
        {"where": "第 1 章", "text": a},
        {"where": "第 2 章", "text": b},
        {"where": "第 1 章", "text": "很短"},
        {"where": "第 1 章", "text": "很短"},
    ]
    groups, truncated = find_duplicates(entries)
    assert truncated is False
    assert any(g["kind"] == "similar" for g in groups)
    assert all(len(g["preview"]) > 10 for g in groups)


def test_scan_reports_no_high_company_name_when_unconfigured() -> None:
    report = scan_docx(_make_docx(), company_names=[])
    company = _by_key(report)["company_name"]
    assert company["risk"] == "pass"
    assert "未配置" in company["message"]


def test_open_bid_marks_company_name_as_passed() -> None:
    report = scan_docx(_make_docx(), company_names=["某某科技有限公司"], bid_mode="open")
    company = _by_key(report)["company_name"]
    assert company["risk"] == "pass"
    assert company["count"] == 0
    assert "明标" in company["message"]
    assert company["locations"], "明标下仍保留命中位置供人工查看"
    assert report["meta"]["bid_mode"] == "open"


def test_open_bid_marks_header_footer_as_passed() -> None:
    report = scan_docx(_make_docx(), company_names=["某某科技有限公司"], bid_mode="open")
    hf = _by_key(report)["header_footer_identity"]
    assert hf["risk"] == "pass"
    assert hf["count"] == 0
    assert "明标" in hf["message"]
    assert hf["locations"], "明标下仍保留命中位置供人工查看"


def test_scan_tender_without_sections_returns_not_ready_report() -> None:
    from uuid import uuid4

    from app.core.db import SessionLocal
    from app.core.models import Tender
    from app.services.anonymity import scan_tender

    with SessionLocal() as session, session.begin():
        row = Tender(filename=f"无章节暗标扫描_{uuid4().hex[:8]}.pdf", status="parsed", meta={})
        session.add(row)
        session.flush()
        tender_id = row.id
    try:
        with SessionLocal() as session:
            report = scan_tender(session, tender_id)
    finally:
        with SessionLocal() as session, session.begin():
            row = session.get(Tender, tender_id)
            if row is not None:
                session.delete(row)
    assert report["not_ready"] is True
    assert report["items"] == [] and report["duplicates"] == []
    assert report["stats"]["high"] == 0
    assert report["mode"]["effective"] == "open"


def test_detect_bid_mode_marks_dark_only_with_evidence() -> None:
    mode, evidence = detect_bid_mode([(1, "本项目采用暗标评审，正文不得出现投标人名称。")])
    assert mode == "dark"
    assert evidence and evidence[0]["page"] == 1
    assert "暗标" in evidence[0]["keyword"]

    mode, evidence = detect_bid_mode([(1, "本项目为明标，投标文件需加盖公章。")])
    assert mode == "open"
    assert evidence == []


def test_detect_bid_mode_ignores_sample_packaging_rules() -> None:
    # 货物采购里"样品外包装上不得出现投标人全称/标识"是样品标识要求，不是暗标要求
    mode, evidence = detect_bid_mode(
        [(125, "5、样品标识要求：样品外包装上不得出现投标人的全称、标志或标识等字样和品牌标志、标识及特殊标记。")]
    )
    assert mode == "open"
    assert evidence == []


def test_detect_bid_mode_still_accepts_body_anonymity_rule() -> None:
    mode, evidence = detect_bid_mode([(8, "暗标规则：技术方案正文不得出现投标人名称、人员姓名等任何标识。")])
    assert mode == "dark"
    assert evidence


def test_duplicates_are_classified_and_have_stable_ids() -> None:
    template_note = "说明：该章为证照/证明材料类章节，请插入真实有效的扫描件，并核对单位名称、有效期，确保材料清晰完整并与招标文件要求一致。"
    formal = "本公司郑重声明，根据政府采购促进中小企业发展管理办法的规定参加本次采购活动，并承担相应责任。"
    body = "本项目采用分层架构设计，通过统一网关完成鉴权、限流、审计和链路追踪，保障系统稳定可靠运行。"
    entries = [
        {"where": "第 1 章《第一章 营业执照》", "text": template_note},
        {"where": "第 2 章《第二章 资格证明》", "text": template_note},
        {"where": "第 3 章《第三章 中小企业声明函》", "text": formal},
        {"where": "第 11 章《第十一章 中小企业声明函（货物）格式》", "text": formal},
        {"where": "第 6 章《第六章 服务方案》", "text": body},
        {"where": "第 7 章《第七章 技术方案》", "text": body},
    ]
    groups, _ = find_duplicates(entries)
    by_cat = {g["category"] for g in groups}
    assert "template" not in by_cat, "模板说明保留正文，但不再计入内部重复问题"
    assert {"format", "content"} <= by_cat
    assert all(template_note not in g["preview"] for g in groups)
    assert all(g["id"] and g["fingerprint"] for g in groups)

    again, _ = find_duplicates(entries)
    assert [g["id"] for g in groups] == [g["id"] for g in again]


def test_scan_does_not_count_merged_table_cell_as_duplicate() -> None:
    doc = Document()
    doc.add_heading("技术方案", level=1)
    table = doc.add_table(rows=1, cols=3)
    merged = table.cell(0, 0).merge(table.cell(0, 1))
    merged.text = DUP
    table.cell(0, 2).text = "另一格独立内容，不与合并格重复。"
    buf = BytesIO()
    doc.save(buf)
    report = scan_docx(buf.getvalue(), company_names=[])
    assert report["stats"]["duplicate_groups"] == 0, "同一个合并单元格被 row.cells 重复返回，不是内部重复"


def test_scan_does_not_count_same_row_requirement_and_response_as_duplicate() -> None:
    required = (
        "储水池1个、纸箱1个、地垫1个、维修用品≥1套"
        "（补丁材料≥5块、剪刀≥1把、胶黏剂≥1箱、纱布≥1块、毛刷≥1把）"
    )
    doc = Document()
    doc.add_heading("技术指标偏离表", level=1)
    table = doc.add_table(rows=2, cols=5)
    headers = ["序号", "参数项", "招标要求", "投标响应", "偏离结论"]
    for idx, value in enumerate(headers):
        table.rows[0].cells[idx].text = value
    values = ["62", "配置构成", required, f"满足：{required}", "无偏离"]
    for idx, value in enumerate(values):
        table.rows[1].cells[idx].text = value
    buf = BytesIO()
    doc.save(buf)
    report = scan_docx(buf.getvalue(), company_names=[])
    assert report["stats"]["duplicate_groups"] == 0, "同一表格行的招标要求与投标响应是并列字段，不应当判为内部重复"


def test_same_chapter_duplicate_is_not_classified_as_format_chapter() -> None:
    entries = [
        {"where": "第 1 章《第一章　服务方案》", "text": DUP},
        {"where": "第 1 章《第一章　服务方案》· 表格第 2 行", "text": DUP},
    ]
    groups, _ = find_duplicates(entries)
    assert len(groups) == 1
    assert groups[0]["category"] == "content"


def test_apply_ignores_hides_matching_items_and_duplicates() -> None:
    report = scan_docx(_make_docx(), company_names=["某某科技有限公司"], bid_mode="open")
    revisions = _by_key(report)["revisions"]
    group = report["duplicates"][0]
    meta = {
        "anonymity_ignores": {
            "items": {"revisions": {"fingerprint": revisions["fingerprint"], "ignored_at": "2026-12-20 21:00"}},
            "duplicates": {group["id"]: {"fingerprint": group["fingerprint"], "ignored_at": "2026-12-20 21:00"}},
        }
    }
    _apply_ignores(report, meta)
    assert _by_key(report).get("revisions") is None
    assert report["duplicates"] == []
    assert report["ignored"]["total"] == 2
    assert report["ignored"]["items"][0]["label"] == revisions["label"]
    assert report["ignored"]["duplicates"][0]["id"] == group["id"]

    stale_meta = {
        "anonymity_ignores": {
            "items": {"revisions": {"fingerprint": "stale-fp", "ignored_at": "x"}},
            "duplicates": {},
        }
    }
    fresh = scan_docx(_make_docx(), company_names=["某某科技有限公司"], bid_mode="open")
    _apply_ignores(fresh, stale_meta)
    assert _by_key(fresh)["revisions"]["risk"] == "medium"
    assert fresh["ignored"]["total"] == 0


def test_accepting_all_duplicates_updates_summary_and_ignores_legacy_summary() -> None:
    report = scan_docx(_make_docx(), company_names=[])
    assert _by_key(report)["duplicates"]["risk"] == "medium"
    assert len(report["duplicates"]) >= 1
    legacy = {
        "anonymity_ignores": {
            "items": {"duplicates": {"fingerprint": _by_key(report)["duplicates"]["fingerprint"], "ignored_at": "x"}},
            "duplicates": {},
        }
    }
    _apply_ignores(report, legacy)
    assert _by_key(report)["duplicates"]["risk"] == "medium"
    assert len(report["duplicates"]) >= 1
    assert report["ignored"]["total"] == 0

    # 接受每一组重复后，汇总项自动变为通过、计数归零
    meta = {
        "anonymity_ignores": {
            "items": {},
            "duplicates": {
                g["id"]: {"fingerprint": g["fingerprint"], "ignored_at": "2026-12-20 21:00"}
                for g in report["duplicates"]
            },
        }
    }
    _apply_ignores(report, meta)
    summary = _by_key(report)["duplicates"]
    assert report["duplicates"] == []
    assert summary["risk"] == "pass"
    assert summary["count"] == 0
    assert "未发现" in summary["message"]
    assert report["stats"]["duplicate_groups"] == 0
    assert report["ignored"]["duplicates"]
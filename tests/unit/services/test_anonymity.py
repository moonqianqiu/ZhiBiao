"""暗标元数据与内部重复检查的单元测试。"""

from __future__ import annotations

import zipfile
from io import BytesIO

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import RGBColor

from app.services.anonymity import find_duplicates, scan_docx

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
    report = scan_docx(data, company_names=["某某科技有限公司"])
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
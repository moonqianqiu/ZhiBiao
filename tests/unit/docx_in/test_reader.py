"""标书解析：现场用 python-docx 造文件，确认切章、兜底与统计都对。"""

from __future__ import annotations

from io import BytesIO

from docx import Document

from app.docx_in.reader import read_docx


def _docx_bytes(build) -> bytes:
    doc = Document()
    build(doc)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_split_by_heading_style() -> None:
    def build(doc):
        doc.add_heading("第一章 投标函", level=1)
        doc.add_paragraph("我方决定参加本项目投标。")
        doc.add_heading("第二章 报价说明", level=1)
        doc.add_paragraph("投标总价为 3000000 元。")
        doc.add_paragraph("分项合计与总价一致。")

    got = read_docx(_docx_bytes(build))

    assert got.by_style is True
    assert [s.title for s in got.sections] == ["第一章 投标函", "第二章 报价说明"]
    assert "我方决定参加本项目投标" in got.sections[0].body
    assert "投标总价为 3000000 元" in got.sections[1].body
    assert got.paragraphs >= 3
    assert got.chars > 20


def test_fallback_to_numbered_lines() -> None:
    """整份没有标题样式时按编号行切，不能让正文被当成章节。"""

    def build(doc):
        doc.add_paragraph("投标文件")
        doc.add_paragraph("第一章 商务部分")
        doc.add_paragraph("一、投标函")
        doc.add_paragraph("我方承诺按期完成。")
        doc.add_paragraph("二、资格证明")
        doc.add_paragraph("营业执照复印件见附件。")

    got = read_docx(_docx_bytes(build))

    assert got.by_style is False
    titles = [s.title for s in got.sections]
    assert any("第一章 商务部分" in t for t in titles)
    assert any("投标函" in t for t in titles)
    joined = "\n".join(s.body for s in got.sections)
    assert "我方承诺按期完成" in joined
    # 正文里的普通句子没有被提升成章节
    assert not any(s.title.strip() == "我方承诺按期完成。" for s in got.sections)


def test_numbered_fallback_keeps_list_lines_in_body() -> None:
    """有 3 个以上“第X章”时只按章切；“一、”“1.” 是正文列表，不能再切出新章。"""

    def build(doc):
        for name in ("一", "二", "三"):
            doc.add_paragraph(f"第{name}章 章节{name}")
            doc.add_paragraph("1. 具有独立承担民事责任的能力；")
            doc.add_paragraph("一、总体思路")
            doc.add_paragraph("2. 具有良好的商业信誉和健全的财务会计制度。")

    got = read_docx(_docx_bytes(build))

    assert got.by_style is False
    assert [s.title for s in got.sections] == ["第一章 章节一", "第二章 章节二", "第三章 章节三"]
    assert "1. 具有独立承担民事责任的能力" in got.sections[0].body
    assert "一、总体思路" in got.sections[1].body


def test_tables_counted() -> None:
    def build(doc):
        doc.add_heading("第一章 分项报价", level=1)
        table = doc.add_table(rows=2, cols=2)
        table.cell(0, 0).text = "项目"
        table.cell(0, 1).text = "金额"
        table.cell(1, 0).text = "设备"
        table.cell(1, 1).text = "1000000"

    got = read_docx(_docx_bytes(build))

    assert got.tables == 1
    assert "设备" in got.sections[0].body


def test_whole_doc_without_heading_stays_one_section() -> None:
    def build(doc):
        doc.add_paragraph("这是一段没有任何编号和标题的正文。")

    got = read_docx(_docx_bytes(build))

    assert len(got.sections) == 1
    assert got.sections[0].title == "封面及未编号内容"
    assert "没有任何编号" in got.sections[0].body
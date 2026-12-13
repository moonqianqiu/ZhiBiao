from __future__ import annotations

from docx import Document

from app.export.docx import export_docx, verify_docx


def sample_gen() -> dict:
    return {
        "sections": [
            {
                "seq": 1,
                "title": "（一）投标函",
                "strategy": "quoted",
                "body": "（招标人名称）：我方报价为【待填写】元。",
                "blocks": [
                    {"type": "text", "text": "（招标人名称）："},
                    {"type": "text", "text": "我方报价为【待填写】元。"},
                ],
            },
            {
                "seq": 2,
                "title": "（二）投标函附录",
                "strategy": "quoted",
                "body": "序号 | 条款名称 | 约定内容",
                "blocks": [
                    {
                        "type": "table",
                        "rows": [["序号", "条款名称", "约定内容"], ["1", "项目经理", "【待填写】"]],
                    }
                ],
            },
            {
                "seq": 3,
                "title": "施工组织设计",
                "strategy": "llm",
                "body": "我方按招标文件要求组织施工。\n\n配置 12 名作业人员。",
                "blocks": [
                    {"type": "text", "text": "我方按招标文件要求组织施工。"},
                    {"type": "text", "text": "配置 12 名作业人员。"},
                ],
            },
        ]
    }


def test_export_creates_docx_with_tables_and_pending_list(tmp_path) -> None:
    out = tmp_path / "bid.docx"
    path = export_docx(sample_gen(), {"project_name": "某供水工程", "project_code": "ZB-001"}, out)
    assert path.exists() and path.stat().st_size > 5000

    doc = Document(str(path))
    texts = [p.text for p in doc.paragraphs]
    assert any("某供水工程" in t for t in texts)
    assert any("待填清单" in t for t in texts)
    # 正文 1 张 + 待填清单 1 张
    assert len(doc.tables) == 2
    assert doc.tables[0].rows[0].cells[0].text == "序号"
    # 保留招标文件原编号：（一）落为二级标题，普通标题编"第X章"
    headings = [(p.style.name, p.text) for p in doc.paragraphs if p.style.name.startswith("Heading")]
    assert ("Heading 2", "（一）投标函") in headings
    assert ("Heading 1", "第一章　施工组织设计") in headings
    # 封面独立一节，页眉页脚从正文节起
    assert len(doc.sections) == 2
    assert "投标文件" in doc.sections[1].header.paragraphs[0].text


def test_verify_reports_counts(tmp_path) -> None:
    gen = sample_gen()
    path = export_docx(gen, {"project_name": "某工程"}, tmp_path / "v.docx")
    info = verify_docx(path, gen)
    assert info["tables"] == 2
    assert info["sections_expected"] == 3
    assert info["ok"] is True
    assert info["placeholders"] == 2


def test_verify_fails_when_document_empty(tmp_path) -> None:
    from docx import Document as D

    p = tmp_path / "empty.docx"
    D().save(str(p))
    info = verify_docx(p, sample_gen())
    assert info["ok"] is False

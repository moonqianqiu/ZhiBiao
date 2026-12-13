"""公司模板：只继承样式，不继承正文。"""

from __future__ import annotations

from uuid import uuid4

import pytest
from docx import Document
from docx.shared import Cm, Pt

from app.config import get_settings
from app.export.docx import export_docx
from app.export.template_store import delete_template, has_template, save_template, template_path


def _make_template(path) -> None:
    doc = Document()
    section = doc.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(3.5)  # 与内置的 2.54 不同，用来验证是否继承
    doc.styles["Heading 1"].font.size = Pt(20)
    doc.sections[0].header.paragraphs[0].text = "公司标识"
    doc.sections[0].footer.paragraphs[0].text = "模板页脚"
    doc.add_paragraph("模板正文占位，不应出现在成品里")
    doc.save(str(path))


@pytest.fixture()
def template_id():
    tid = uuid4()
    get_settings().ensure_dirs()
    yield tid
    delete_template(tid)


def test_save_rejects_empty_and_non_docx(template_id) -> None:
    with pytest.raises(RuntimeError, match="空的"):
        save_template(template_id, b"")
    with pytest.raises(RuntimeError, match="不是 docx"):
        save_template(template_id, b"not a zip file")
    assert not has_template(template_id)


def test_save_and_delete(template_id, tmp_path) -> None:
    src = tmp_path / "company.docx"
    _make_template(src)
    save_template(template_id, src.read_bytes())
    assert has_template(template_id)
    assert template_path(template_id).is_file()
    assert delete_template(template_id) is True
    assert not has_template(template_id)
    assert delete_template(template_id) is False


def test_corrupted_docx_is_rejected(template_id) -> None:
    # zip 头对但内容不是 docx 包：应当报“无法解析”，且不留下半成品
    with pytest.raises(RuntimeError, match="无法解析"):
        save_template(template_id, b"PK\x03\x04broken")
    assert not has_template(template_id)


def test_export_keeps_template_styles_and_drops_text(template_id, tmp_path) -> None:
    tpl = template_path(template_id)
    _make_template(tpl)
    gen = {
        "sections": [
            {
                "title": "第一章 投标函",
                "blocks": [{"type": "text", "text": "我方参加本项目投标。"}],
                "body": "我方参加本项目投标。",
            }
        ]
    }
    meta = {"project_name": "测试项目", "date": "2026-12-13"}
    out = tmp_path / "out.docx"
    export_docx(gen, meta, out, None, template=tpl)

    doc = Document(str(out))
    texts = [p.text for p in doc.paragraphs]
    assert "模板正文占位，不应出现在成品里" not in texts
    assert any("我方参加本项目投标" in t for t in texts)
    assert doc.styles["Heading 1"].font.size == Pt(20)
    # Word 里以 twip 存边距，读回会有几十 EMU 的取整误差
    assert abs(doc.sections[0].top_margin - Cm(3.5)) < Cm(0.01)
    assert abs(doc.sections[1].top_margin - Cm(3.5)) < Cm(0.01)

    # 页眉沿用模板的公司标识；封面不留页码，正文页脚换成 PAGE 域
    assert "公司标识" in doc.sections[1].header.paragraphs[0].text
    assert "模板页脚" not in doc.sections[0].footer.paragraphs[0].text
    assert "PAGE" in doc.sections[1].footer._element.xml
    assert "PAGE" not in doc.sections[0].footer._element.xml

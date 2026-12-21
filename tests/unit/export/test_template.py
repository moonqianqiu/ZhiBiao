"""公司模板：只继承样式，不继承正文。"""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest
from docx import Document
from docx.shared import Cm, Pt

from app.config import get_settings
from app.export import template_store
from app.export.docx import export_docx
from app.export.template_store import (
    builtin_template_info,
    create_library_template,
    delete_library_template,
    delete_template,
    get_library_template,
    has_template,
    list_library_templates,
    replace_library_template_file,
    resolve_project_template,
    save_template,
    template_path,
    update_library_template,
)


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


def test_template_normal_font_applies_to_body(template_id, tmp_path) -> None:
    tpl = template_path(template_id)
    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = "仿宋"
    normal.font.size = Pt(14)
    rpr = normal.element.get_or_add_rPr()
    rfonts = rpr.get_or_add_rFonts()
    from docx.oxml.ns import qn

    rfonts.set(qn("w:eastAsia"), "仿宋")
    doc.sections[0].header.paragraphs[0].text = "模板页眉"
    doc.save(str(tpl))

    gen = {
        "sections": [
            {
                "title": "第一章 商务响应说明",
                "blocks": [{"type": "text", "text": "我方参加本项目投标，并按模板正文样式导出。"}],
                "body": "",
            }
        ]
    }
    meta = {"project_name": "测试项目", "date": "2026-12-20"}
    out = tmp_path / "body-font.docx"
    export_docx(gen, meta, out, None, template=tpl, include_pending=False)
    result = Document(str(out))
    target = next(p for p in result.paragraphs if "我方参加本项目投标" in p.text)
    assert target.runs[0].font.name == "仿宋"
    assert target.runs[0].font.size == Pt(14)


def test_preview_sample_payload_hides_company_for_dark_mode() -> None:
    from app.services.template_preview import _sample_payload

    gen_open, meta_open = _sample_payload({"bid_mode": "open"})
    gen_dark, meta_dark = _sample_payload({"bid_mode": "dark"})
    assert meta_open["bidder"] == "北京示例环境科技有限公司"
    assert meta_dark["bidder"] != "北京示例环境科技有限公司"
    assert len(gen_open["sections"]) == 2 == len(gen_dark["sections"])
    assert all(sec["blocks"] for sec in gen_open["sections"])


def test_preview_export_skips_blank_toc_and_keeps_chapters(tmp_path) -> None:
    from app.services.template_preview import _sample_payload

    gen, meta = _sample_payload({"bid_mode": "both"})
    out = tmp_path / "preview-sample.docx"
    export_docx(gen, meta, out, None, template=None, include_pending=False, include_toc=False)
    texts = [p.text for p in Document(str(out)).paragraphs]
    assert not any("目" in t and "录" in t for t in texts)
    assert any(t.strip().startswith("第一章") and "商务响应说明" in t for t in texts)
    assert any(t.strip().startswith("第二章") and "项目实施方案" in t for t in texts)
    assert not any(t.count("第一章") > 1 for t in texts)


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


@pytest.fixture()
def template_library(tmp_path, monkeypatch):
    monkeypatch.setattr(template_store, "get_settings", lambda: SimpleNamespace(template_dir=tmp_path))
    return tmp_path


def _template_bytes(tmp_path, name="tpl.docx", *, top_cm=3.5, header="公司标识") -> bytes:
    src = tmp_path / name
    doc = Document()
    section = doc.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(top_cm)
    doc.styles["Heading 1"].font.size = Pt(20)
    section.header.paragraphs[0].text = header
    doc.add_paragraph("模板正文")
    doc.save(str(src))
    return src.read_bytes()


def test_library_crud_analysis_and_default(template_library, tmp_path) -> None:
    first = create_library_template(
        "标准明标.docx",
        _template_bytes(tmp_path),
        name="标准明标",
        category="公司通用",
        bid_mode="open",
    )
    assert first["is_default"] is True
    assert first["bid_mode"] == "open"
    assert first["summary"]["page"] == "A4"
    assert first["summary"]["margins"]["top"] == 3.5
    assert first["summary"]["fonts"]["Heading 1"]["pt"] == 20
    assert any("公司名称" in hint for hint in first["summary"]["identity_hints"])

    second = create_library_template(
        "暗标匿名.docx",
        _template_bytes(tmp_path, "dark.docx", top_cm=2.0, header="项目名称"),
        name="暗标匿名",
        bid_mode="dark",
    )
    assert second["is_default"] is False
    assert len(list_library_templates()) == 2

    updated = update_library_template(second["id"], is_default=True, category="暗标")
    assert updated is not None and updated["is_default"] is True
    assert get_library_template(first["id"])["is_default"] is False

    replaced = replace_library_template_file(
        second["id"],
        "暗标匿名-v2.docx",
        _template_bytes(tmp_path, "dark-v2.docx", top_cm=2.2, header="项目名称"),
    )
    assert replaced is not None
    assert replaced["summary"]["margins"]["top"] == 2.2

    assert delete_library_template(second["id"]) is True
    assert get_library_template(second["id"]) is None
    assert delete_library_template(second["id"]) is False
    assert delete_library_template(first["id"]) is True
    assert list_library_templates() == []


def test_library_rejects_bad_input(template_library) -> None:
    with pytest.raises(RuntimeError, match="适用场景"):
        create_library_template("a.docx", _template_bytes(template_library), bid_mode="secret")
    with pytest.raises(RuntimeError, match="不是 docx"):
        create_library_template("a.docx", b"nope")


def test_builtin_template_summary_is_readonly_fallback() -> None:
    info = builtin_template_info()
    assert info["readonly"] is True and info["bid_mode"] == "both"
    assert info["is_default"] is False
    summary = info["summary"]
    assert summary["page"] == "A4"
    assert summary["margins"] == {"top": 2.54, "bottom": 2.54, "left": 3.0, "right": 2.6}
    assert summary["fonts"]["Normal"]["name"] == "宋体"
    assert summary["fonts"]["Normal"]["pt"] == 12.0
    assert summary["fonts"]["Heading 1"]["pt"] == 16.0
    assert summary["identity_hints"] == ["未在页眉页脚检测到明显公司标识"]


def test_resolve_project_template_recommends_and_protects_dark(template_library, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(template_store, "_effective_bid_mode", lambda session, tender: "open")
    open_tpl = create_library_template(
        "明标.docx", _template_bytes(tmp_path, "open.docx"), name="明标模板", bid_mode="open"
    )
    tender = SimpleNamespace(id=uuid4(), meta={})
    info = resolve_project_template(None, tender)
    assert info["source"] == "default"
    assert info["id"] == open_tpl["id"]
    assert info["path"] is not None and info["path"].is_file()

    info_open = resolve_project_template(None, tender, effective_mode="open")
    assert info_open["path"] is not None
    # 自动推荐遇到暗标：明标默认模板必须被拦住，模板库无兼容模板时回退内置
    info_dark = resolve_project_template(None, tender, effective_mode="dark")
    assert info_dark["path"] is None
    assert info_dark["source"] == "builtin"
    assert "暗标" in info_dark["reason"]

    # 模板库存在通用模板时优先推荐通用模板（暗标专属模板排在其后）
    both_tpl = create_library_template(
        "通用.docx",
        _template_bytes(tmp_path, "both.docx", header="项目名称"),
        name="通用模板",
        bid_mode="both",
    )
    info_both = resolve_project_template(None, tender, effective_mode="dark")
    assert info_both["source"] == "recommended"
    assert info_both["id"] == both_tpl["id"]
    assert info_both["path"] is not None and info_both["path"].is_file()
    assert "通用模板" in info_both["reason"]

    dark_tpl = create_library_template(
        "暗标.docx",
        _template_bytes(tmp_path, "dark2.docx", header="项目名称"),
        name="暗标模板",
        bid_mode="dark",
    )
    # 暗标专属模板优先级高于通用模板
    info_dark_auto = resolve_project_template(None, tender, effective_mode="dark")
    assert info_dark_auto["source"] == "recommended"
    assert info_dark_auto["id"] == dark_tpl["id"]
    assert "暗标模板" in info_dark_auto["reason"]
    # 明标项目仍走默认模板
    assert resolve_project_template(None, tender, effective_mode="open")["source"] == "default"
    tender.meta = {"template_id": dark_tpl["id"]}
    info_selected = resolve_project_template(None, tender, effective_mode="dark")
    assert info_selected["source"] == "selected"
    assert info_selected["id"] == dark_tpl["id"]

    tender.meta = {"template_id": open_tpl["id"]}
    blocked = resolve_project_template(None, tender, effective_mode="dark")
    assert blocked["path"] is None and blocked["source"] == "incompatible"

    tender.meta = {"template_id": "builtin"}
    assert resolve_project_template(None, tender)["source"] == "builtin"

    tender.meta = {"template_id": "not-exist"}
    missing = resolve_project_template(None, tender)
    assert missing["path"] is None and missing["source"] == "missing"

    # 旧版项目专属模板：显式保留 legacy 选择时仍可使用
    legacy_bytes = _template_bytes(tmp_path, "legacy.docx")
    save_template(tender.id, legacy_bytes)
    tender.meta = {"template_id": "legacy"}
    legacy = resolve_project_template(None, tender, effective_mode="open")
    assert legacy["source"] == "legacy" and legacy["path"] == template_path(tender.id)
    delete_template(tender.id)

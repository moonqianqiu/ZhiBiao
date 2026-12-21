"""待填清单的签章图片：上传保存、正文标记、填入校验与导出嵌入。"""

from __future__ import annotations

import base64
from uuid import uuid4

import pytest
from docx import Document

from app.config import get_settings
from app.core.db import SessionLocal
from app.core.models import Section, SectionRevision, Tender
from app.export.docx import export_docx
from app.services import fill_images, pipeline

PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


def test_save_image_validates_and_resolves(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "fill_image_dir", tmp_path)
    tender_id = uuid4()
    filename = fill_images.save(tender_id, PNG_1X1)
    assert filename.endswith(".png")
    assert fill_images.resolve(tender_id, filename) is not None
    assert fill_images.resolve(tender_id, "../secret.png") is None
    marker = fill_images.marker(filename)
    assert fill_images.has_marker(marker)
    assert fill_images.marker_files(f"签字：{marker}") == [filename]
    assert fill_images.split_markers(f"A{marker}B") == [(False, "A"), (True, filename), (False, "B")]

    with pytest.raises(ValueError, match="PNG"):
        fill_images.save(tender_id, b"not an image")
    with pytest.raises(ValueError, match="5MB"):
        fill_images.save(tender_id, PNG_1X1 + b"0" * fill_images.MAX_IMAGE_BYTES)


def test_export_embeds_fill_images_without_auto_stamp_duplicate(tmp_path, monkeypatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "fill_image_dir", tmp_path)
    tender_id = uuid4()
    filename = fill_images.save(tender_id, PNG_1X1)
    marker = fill_images.marker(filename)
    stamp_dir = tmp_path / "stamps"
    stamp_dir.mkdir()
    stamp_path = stamp_dir / "seal.png"
    stamp_path.write_bytes(PNG_1X1)
    gen = {
        "sections": [
            {
                "seq": 1,
                "title": "投标函",
                "strategy": "quoted",
                "body": f"投标人（盖章）：{marker}",
                "blocks": [{"type": "text", "text": f"投标人（盖章）：{marker}"}],
            },
            {
                "seq": 2,
                "title": "法定代表人身份证明",
                "strategy": "quoted",
                "body": "表格",
                "blocks": [
                    {
                        "type": "table",
                        "rows": [["项目", "内容"], ["签字", f"法定代表人（签字）：{marker}"]],
                    }
                ],
            },
        ]
    }
    meta = {
        "project_name": "某测试项目",
        "fill_images_dir": str(tmp_path / str(tender_id)),
        "stamps": [{"kind": "company_seal", "path": str(stamp_path), "height_cm": 2.0}],
    }
    out = export_docx(gen, meta, tmp_path / "filled.docx")
    doc = Document(str(out))
    all_text = "\n".join(p.text for p in doc.paragraphs) + "\n" + "\n".join(
        cell.text for table in doc.tables for row in table.rows for cell in row.cells
    )
    assert "ZB_IMG" not in all_text
    assert "签章图片缺失" not in all_text
    # 段落 1 张 + 表格 1 张；自动公章不应再重复盖到已贴图的落款行
    assert len(doc.inline_shapes) == 2


def test_fill_placeholder_accepts_only_existing_fill_image(tmp_path, monkeypatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "fill_image_dir", tmp_path)
    monkeypatch.setattr(pipeline, "read_artifact", lambda *_: {"ok": True})
    monkeypatch.setattr(pipeline, "_save", lambda *_: None)
    monkeypatch.setattr(pipeline, "_refresh_checks", lambda *_a, **_k: None)
    tender_id = uuid4()
    try:
        with SessionLocal() as session, session.begin():
            tender = Tender(filename=f"test_fill_image_{uuid4().hex}.pdf", status="ready", meta={})
            session.add(tender)
            session.flush()
            row = Section(
                tender_id=tender.id,
                seq=1,
                title="投标函",
                strategy="quoted",
                target_words=50,
                body="投标人（盖章）：【待填写】",
                blocks=[{"type": "text", "text": "投标人（盖章）：【待填写】"}],
                word_count=10,
            )
            session.add(row)
            session.flush()
            tender_id, section_id = tender.id, row.id
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"PostgreSQL 不可用：{exc}")

    try:
        missing = fill_images.marker("a" * 32 + ".png")
        with pytest.raises(RuntimeError, match="签章图片不存在"):
            pipeline.fill_placeholder(tender_id, section_id, 1, 0, "【待填写】", missing)

        filename = fill_images.save(tender_id, PNG_1X1)
        marker = fill_images.marker(filename)
        out = pipeline.fill_placeholder(tender_id, section_id, 1, 0, "【待填写】", marker)
        assert out["version"] == 2
        with SessionLocal() as session:
            saved = session.get(Section, section_id)
            assert saved is not None
            text = saved.blocks[0]["text"]
            assert text == f"投标人（盖章）：{marker}"
    finally:
        with SessionLocal() as session, session.begin():
            rows = session.query(Section).filter(Section.tender_id == tender_id).all()
            for row in rows:
                session.query(SectionRevision).filter(SectionRevision.tender_id == tender_id).delete()
                session.delete(row)
            session.query(Tender).filter(Tender.id == tender_id).delete()
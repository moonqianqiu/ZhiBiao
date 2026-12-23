"""章节版本：乐观锁、保存快照、恢复与保留上限。"""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.core.db import SessionLocal
from app.core.models import Section, SectionRevision, Tender
from app.services import pipeline


@pytest.fixture()
def section(monkeypatch):
    try:
        with SessionLocal() as session, session.begin():
            tender = Tender(filename=f"test_versions_{uuid4().hex}.pdf", status="ready", meta={})
            session.add(tender)
            session.flush()
            row = Section(
                tender_id=tender.id,
                seq=1,
                title="测试章",
                strategy="llm",
                target_words=100,
                body="原始内容【待填写：名称】",
                blocks=[{"type": "text", "text": "原始内容【待填写：名称】"}],
                word_count=13,
            )
            session.add(row)
            session.flush()
            ids = (row.id, tender.id)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"PostgreSQL 不可用：{exc}")

    monkeypatch.setattr(pipeline, "read_artifact", lambda *_: {"ok": True})
    monkeypatch.setattr(pipeline, "_save", lambda *_: None)
    monkeypatch.setattr(pipeline, "_refresh_checks", lambda *_a, **_k: None)

    yield ids

    section_id, tender_id = ids
    with SessionLocal() as session, session.begin():
        session.query(SectionRevision).filter(SectionRevision.tender_id == tender_id).delete()
        session.query(Section).filter(Section.id == section_id).delete()
        session.query(Tender).filter(Tender.id == tender_id).delete()


def _blocks(text: str) -> list[dict]:
    return [{"type": "text", "text": text}]


def test_save_bumps_version_and_keeps_snapshot(section) -> None:
    section_id, tender_id = section
    out = pipeline.update_section(tender_id, section_id, _blocks("改后内容"), 1)

    assert out["version"] == 2
    with SessionLocal() as session:
        row = session.get(Section, section_id)
        assert row.version == 2
        rev = session.query(SectionRevision).filter_by(section_id=section_id).one()
    assert rev.version == 1
    assert rev.source == "manual"
    assert rev.blocks == _blocks("原始内容【待填写：名称】")


def test_stale_version_is_rejected(section) -> None:
    section_id, tender_id = section
    with pytest.raises(RuntimeError, match="已被修改"):
        pipeline.update_section(tender_id, section_id, _blocks("冲突内容"), 0)

    with SessionLocal() as session:
        assert session.get(Section, section_id).version == 1
        assert session.query(SectionRevision).filter_by(section_id=section_id).count() == 0


def test_restore_creates_new_version(section) -> None:
    section_id, tender_id = section
    pipeline.update_section(tender_id, section_id, _blocks("第二版"), 1)
    revisions = pipeline.list_revisions(tender_id, section_id)
    out = pipeline.restore_revision(tender_id, section_id, revisions[0]["id"])

    assert out["version"] == 3
    with SessionLocal() as session:
        row = session.get(Section, section_id)
        assert row.version == 3
        assert row.body == "原始内容【待填写：名称】"
        sources = [
            r.source
            for r in session.query(SectionRevision).filter_by(section_id=section_id).order_by("id")
        ]
    assert sources == ["manual", "restore"]


def test_title_can_be_edited(section) -> None:
    section_id, tender_id = section
    out = pipeline.update_section(tender_id, section_id, _blocks("正文"), 1, "新的章节标题")

    assert out["title"] == "新的章节标题"
    with SessionLocal() as session:
        assert session.get(Section, section_id).title == "新的章节标题"


def test_title_too_long_is_rejected(section) -> None:
    section_id, tender_id = section
    with pytest.raises(RuntimeError, match="标题过长"):
        pipeline.update_section(tender_id, section_id, _blocks("正文"), 1, "标" * 201)


def test_fill_placeholder_replaces_single_pattern(section) -> None:
    section_id, tender_id = section
    out = pipeline.fill_placeholder(
        tender_id, section_id, 1, 0, "【待填写：名称】", "北京示例环境科技有限公司"
    )

    assert out["version"] == 2
    with SessionLocal() as session:
        row = session.get(Section, section_id)
        assert row.body == "原始内容北京示例环境科技有限公司"
        rev = session.query(SectionRevision).filter_by(section_id=section_id).one()
    assert rev.source == "fill"
    assert rev.blocks == _blocks("原始内容【待填写：名称】")


def test_fill_placeholder_replaces_only_target_occurrence(section) -> None:
    section_id, tender_id = section
    pipeline.update_section(tender_id, section_id, _blocks("甲方____，乙方____"), 1)
    out = pipeline.fill_placeholder(tender_id, section_id, 2, 0, "____", "甲公司", occurrence=0)

    assert out["version"] == 3
    with SessionLocal() as session:
        assert session.get(Section, section_id).body == "甲方甲公司，乙方____"


def test_fill_placeholder_multiline_splits_paragraphs(section) -> None:
    section_id, tender_id = section
    pipeline.update_section(tender_id, section_id, _blocks("方案： 【待填写：方案】"), 1)
    pipeline.fill_placeholder(tender_id, section_id, 2, 0, "【待填写：方案】", "第一段\n第二段")

    with SessionLocal() as session:
        row = session.get(Section, section_id)
        assert [b["text"] for b in row.blocks] == ["方案： 第一段", "第二段"]
        assert row.body == "方案： 第一段\n第二段"


def test_fill_placeholder_replaces_date_template(section) -> None:
    section_id, tender_id = section
    pipeline.update_section(tender_id, section_id, _blocks("日期：_____年______月______日"), 1)
    pipeline.fill_placeholder(tender_id, section_id, 2, 0, "_____年______月______日", "2026年12月17日")

    with SessionLocal() as session:
        assert session.get(Section, section_id).body == "日期：2026年12月17日"


def test_fill_placeholder_rejects_stale_version(section) -> None:
    section_id, tender_id = section
    with pytest.raises(RuntimeError, match="已被修改"):
        pipeline.fill_placeholder(
            tender_id, section_id, 0, 0, "【待填写：名称】", "北京示例环境科技有限公司"
        )


def test_fill_placeholder_rejects_missing_pattern(section) -> None:
    section_id, tender_id = section
    with pytest.raises(RuntimeError, match="已不存在"):
        pipeline.fill_placeholder(tender_id, section_id, 1, 0, "没有这个占位符", "值")


def test_fill_placeholder_rejects_negative_table_cell(section) -> None:
    section_id, tender_id = section
    blocks = [
        {
            "type": "table",
            "rows": [["____", "B"], ["C", "____"]],
        }
    ]
    pipeline.update_section(tender_id, section_id, blocks, 1)

    with pytest.raises(RuntimeError, match="表格位置已变化"):
        pipeline.fill_placeholder(
            tender_id, section_id, 2, 0, "____", "X", row=-1, col=0
        )
    with pytest.raises(RuntimeError, match="表格位置已变化"):
        pipeline.fill_placeholder(
            tender_id, section_id, 2, 0, "____", "X", row=0, col=-1
        )
    with SessionLocal() as session:
        row = session.get(Section, section_id)
        assert row is not None and row.version == 2
        assert row.blocks == blocks


def test_apply_fills_ignores_negative_table_cell(section) -> None:
    section_id, tender_id = section
    blocks = [{"type": "table", "rows": [["A", "B"], ["____", "D"]]}]
    pipeline.update_section(tender_id, section_id, blocks, 1)

    out = pipeline.apply_fills(
        tender_id,
        [
            {
                "section_id": section_id,
                "block_index": 0,
                "row": -1,
                "col": 0,
                "pattern": "____",
                "value": "误填",
            }
        ],
    )

    assert out["replaced"] == 0
    with SessionLocal() as session:
        row = session.get(Section, section_id)
        assert row is not None and row.blocks == blocks


def test_revisions_are_capped(section) -> None:
    section_id, tender_id = section
    version = 1
    for i in range(25):
        out = pipeline.update_section(
            tender_id, section_id, _blocks(f"第 {i} 次"), version
        )
        version = out["version"]

    with SessionLocal() as session:
        count = session.query(SectionRevision).filter_by(section_id=section_id).count()
    assert count == pipeline.MAX_REVISIONS


def test_apply_fills_replaces_only_selected_occurrence(section) -> None:
    """预览弹窗按勾选回填：只替换选中的那一处，未勾选的保持原样。"""
    section_id, tender_id = section
    pipeline.update_section(tender_id, section_id, _blocks("甲方____，乙方____"), 1)
    out = pipeline.apply_fills(
        tender_id,
        [
            {
                "section_id": section_id,
                "block_index": 0,
                "pattern": "____",
                "occurrence": 1,
                "value": "乙公司",
            }
        ],
    )

    assert out["replaced"] == 1
    with SessionLocal() as session:
        assert session.get(Section, section_id).body == "甲方____，乙方乙公司"

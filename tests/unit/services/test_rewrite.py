"""段落级改写：生成建议、素材引用、预览确认后应用、版本与冲突。"""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.config import get_settings
from app.core.db import SessionLocal
from app.core.models import RewriteSuggestion, Section, SectionRevision, Tender
from app.services import pipeline


class FakeLLM:
    def __init__(self, cfg, on_usage=None):
        self.stage = ""
        self.available = True
        self.prompts: list[tuple[str, str]] = []

    def call_text(self, system: str, user: str, max_tokens: int = 0) -> str:
        self.prompts.append((system, user))
        return "```text\n改写后的第一段，保留【待填写：名称】。\n\n改写后的第二段，补充实施步骤。\n```"


@pytest.fixture()
def section(monkeypatch):
    try:
        with SessionLocal() as session, session.begin():
            tender = Tender(filename=f"test_rewrite_{uuid4().hex}.pdf", status="ready", meta={})
            session.add(tender)
            session.flush()
            row = Section(
                tender_id=tender.id,
                seq=1,
                title="技术方案",
                strategy="llm",
                target_words=200,
                body="原始段落【待填写：名称】，描述系统架构。\n第二段原文。",
                blocks=[
                    {"type": "text", "text": "原始段落【待填写：名称】，描述系统架构。"},
                    {"type": "text", "text": "第二段原文。"},
                ],
                word_count=26,
                version=1,
            )
            session.add(row)
            session.flush()
            ids = (row.id, tender.id)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"PostgreSQL 不可用：{exc}")

    def fake_read_artifact(tender_id, name):
        if name == "extract":
            return {"scores": [{"seq": 1, "factor": "技术方案完整性与可操作性"}]}
        if name == "outline":
            return {"sections": [{"seq": 1, "score_item_ids": [1]}]}
        return {}

    monkeypatch.setattr(pipeline, "read_artifact", fake_read_artifact)
    monkeypatch.setattr(pipeline, "_save", lambda *_: None)
    monkeypatch.setattr(pipeline, "_refresh_checks", lambda *_a, **_k: None)
    monkeypatch.setattr(pipeline, "LLMClient", FakeLLM)

    queries: list[str] = []

    def fake_search(session, query, top_k=3, cfg=None):
        queries.append(query)
        return (
            "【可引用的企业素材（来自企业素材库）】\n[素材1] 《智慧校园方案》 · 系统架构\n微服务架构",
            [{"chunk_id": 1, "document_id": "d1", "title": "智慧校园方案", "heading": "系统架构", "page": 2}],
        )

    monkeypatch.setattr(pipeline.knowledge, "search_for_generation", fake_search)
    monkeypatch.setattr(pipeline, "_REWRITE_QUERIES", queries, raising=False)

    yield ids

    section_id, tender_id = ids
    with SessionLocal() as session, session.begin():
        session.query(RewriteSuggestion).filter(RewriteSuggestion.tender_id == tender_id).delete()
        session.query(SectionRevision).filter(SectionRevision.tender_id == tender_id).delete()
        session.query(Section).filter(Section.id == section_id).delete()
        session.query(Tender).filter(Tender.id == tender_id).delete()


def test_rewrite_creates_pending_suggestion_with_citations(section) -> None:
    section_id, tender_id = section
    cfg = get_settings()
    out = pipeline.rewrite_block(
        tender_id,
        {
            "section_id": section_id,
            "block_index": 0,
            "mode": "expand",
            "target_words": 220,
            "instruction": "突出实施步骤",
            "use_materials": True,
        },
        cfg,
    )
    assert out["word_before"] == len("原始段落【待填写：名称】，描述系统架构。")
    assert out["word_after"] > 0
    queries = pipeline._REWRITE_QUERIES
    assert any("技术方案" in q and "技术方案完整性与可操作性" in q for q in queries)

    with SessionLocal() as session:
        sugg = session.get(RewriteSuggestion, out["rewrite_id"])
        assert sugg is not None
        assert sugg.status == "pending"
        assert sugg.mode == "expand"
        assert sugg.instruction == "突出实施步骤"
        assert "【待填写：名称】" in sugg.proposed_text
        assert not sugg.proposed_text.startswith("```")
        assert sugg.citations and sugg.citations[0]["title"] == "智慧校园方案"
        assert sugg.meta["target_words"] == 220
        assert sugg.section_version == 1


def test_apply_rewrite_splits_paragraphs_and_marks_history(section) -> None:
    section_id, tender_id = section
    cfg = get_settings()
    out = pipeline.rewrite_block(
        tender_id,
        {"section_id": section_id, "block_index": 0, "mode": "expand", "use_materials": True},
        cfg,
    )
    saved = pipeline.apply_rewrite(tender_id, out["rewrite_id"])

    assert saved["version"] == 2
    with SessionLocal() as session:
        row = session.get(Section, section_id)
        assert len(row.blocks) == 3
        assert row.blocks[0]["text"].startswith("改写后的第一段")
        assert row.blocks[1]["text"].startswith("改写后的第二段")
        assert row.blocks[2]["text"] == "第二段原文。"
        assert row.citations and row.citations[0]["title"] == "智慧校园方案"
        rev = session.query(SectionRevision).filter_by(section_id=section_id).one()
        assert rev.source == "rewrite"
        assert rev.version == 1
        sugg = session.get(RewriteSuggestion, out["rewrite_id"])
        assert sugg.status == "applied"

    with pytest.raises(RuntimeError, match="已处理"):
        pipeline.apply_rewrite(tender_id, out["rewrite_id"])


def test_rewrite_rejects_table_or_missing_block(section) -> None:
    section_id, tender_id = section
    cfg = get_settings()
    with pytest.raises(RuntimeError, match="段落位置"):
        pipeline.rewrite_block(
            tender_id, {"section_id": section_id, "block_index": 9, "mode": "polish"}, cfg
        )
    with pytest.raises(RuntimeError, match="不支持的改写模式"):
        pipeline.rewrite_block(
            tender_id, {"section_id": section_id, "block_index": 0, "mode": "xx"}, cfg
        )
    pipeline.update_section(
        tender_id,
        section_id,
        [{"type": "table", "rows": [["a", "b"], ["c", "d"]]}],
        1,
    )
    with pytest.raises(RuntimeError, match="文本段落"):
        pipeline.rewrite_block(
            tender_id, {"section_id": section_id, "block_index": 0, "mode": "polish"}, cfg
        )


def test_stale_rewrite_cannot_apply_and_can_discard(section) -> None:
    section_id, tender_id = section
    cfg = get_settings()
    out = pipeline.rewrite_block(
        tender_id,
        {"section_id": section_id, "block_index": 0, "mode": "polish", "use_materials": False},
        cfg,
    )
    pipeline.update_section(
        tender_id, section_id, [{"type": "text", "text": "人工改过"}], 1
    )
    with pytest.raises(RuntimeError, match="已被修改"):
        pipeline.apply_rewrite(tender_id, out["rewrite_id"])

    out2 = pipeline.rewrite_block(
        tender_id,
        {"section_id": section_id, "block_index": 0, "mode": "shorten", "use_materials": False},
        cfg,
    )
    assert pipeline.discard_rewrite(tender_id, out2["rewrite_id"]) is True
    assert pipeline.discard_rewrite(tender_id, out2["rewrite_id"]) is True
    with SessionLocal() as session:
        sugg = session.get(RewriteSuggestion, out2["rewrite_id"])
        assert sugg.status == "discarded"
    with pytest.raises(RuntimeError, match="已处理"):
        pipeline.apply_rewrite(tender_id, out2["rewrite_id"])
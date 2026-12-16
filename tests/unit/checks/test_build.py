from __future__ import annotations

from app.checks.build import build_context


def _extract() -> dict:
    return {
        "facts": [
            {"fact_key": "project_name", "value": "某工程", "state": "ok", "page": 3},
            {"fact_key": "price_cap", "value": "300", "unit": "万元", "state": "ok", "page": 5},
        ],
        "scores": [
            {"seq": 1, "factor": "施工方案", "standard": "内容完整", "max_score": 20, "page": 40},
        ],
        "formats": [{"title": "投标函", "page": 183}],
        "rejects": [],
    }


def _outline() -> dict:
    return {
        "sections": [
            {
                "id": 7,
                "seq": 1,
                "title": "投标函",
                "strategy": "quoted",
                "target_words": 500,
                "score_item_ids": [],
            },
            {
                "id": 8,
                "seq": 2,
                "title": "施工方案",
                "strategy": "llm",
                "target_words": 1200,
                "score_item_ids": [1],
            },
        ]
    }


def _gen() -> dict:
    return {
        "sections": [
            {"seq": 1, "title": "投标函", "strategy": "quoted", "body": "致：招标人", "word_count": 4},
            {"seq": 2, "title": "施工方案", "strategy": "llm", "body": "我方按图施工。", "word_count": 6},
        ]
    }


def test_context_uses_outline_ids_and_generated_bodies() -> None:
    ctx = build_context(_extract(), _outline(), _gen())
    assert [s.id for s in ctx.sections] == [7, 8]
    assert ctx.sections[1].body == "我方按图施工。"
    assert ctx.sections[1].score_item_ids == [1]
    assert ctx.sections[0].source_tag == "quoted"


def test_context_keeps_facts_and_required_forms() -> None:
    ctx = build_context(_extract(), _outline(), _gen())
    assert ctx.facts["price_cap"].value == "300"
    assert ctx.facts["price_cap"].unit == "万元"
    assert "投标函" in ctx.required_sections
    assert ctx.score_items[0].factor == "施工方案"


def test_context_handles_missing_generation_body() -> None:
    ctx = build_context(_extract(), _outline(), {"sections": []})
    assert ctx.sections[0].body == ""
    assert ctx.sections[0].word_count == 0


def test_context_passes_score_kind_and_defaults_to_score() -> None:
    extract = _extract()
    extract["scores"].append(
        {"seq": 2, "kind": "veto", "factor": "形式评审", "standard": "", "max_score": None, "page": 40}
    )
    ctx = build_context(extract, _outline(), _gen())
    assert [s.kind for s in ctx.score_items] == ["score", "veto"]

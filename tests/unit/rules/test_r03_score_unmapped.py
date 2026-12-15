from __future__ import annotations

from app.rules.base import State
from app.rules.catalog.r03_score_unmapped import rule
from app.rules.context import CheckContext, ScoreItemView, SectionView


def test_pass_when_all_items_mapped() -> None:
    ctx = CheckContext(
        score_items=[ScoreItemView(id=1, factor="施工方案"), ScoreItemView(id=2, factor="业绩")],
        sections=[SectionView(id=1, title="施工方案", score_item_ids=[1, 2])],
    )
    assert rule.evaluate(ctx) == []


def test_must_fix_lists_unmapped_factor() -> None:
    ctx = CheckContext(
        score_items=[ScoreItemView(id=1, factor="施工方案"), ScoreItemView(id=2, factor="业绩", page=55)],
        sections=[SectionView(id=1, title="施工方案", score_item_ids=[1])],
    )
    results = rule.evaluate(ctx)
    assert len(results) == 1
    assert results[0].state is State.MUST_FIX
    assert "业绩" in results[0].message
    assert results[0].page == 55


def test_unverifiable_without_score_items() -> None:
    results = rule.evaluate(CheckContext(sections=[SectionView(id=1, title="投标函")]))
    assert results[0].state is State.UNVERIFIABLE


def test_procedural_rows_not_reported() -> None:
    ctx = CheckContext(
        score_items=[
            ScoreItemView(id=1, factor="投标人得分", standard="投标人得分=A+B+C+D"),
            ScoreItemView(id=2, factor="施工组织设计"),
        ],
        sections=[SectionView(id=1, title="施工组织设计", score_item_ids=[2])],
    )
    assert rule.evaluate(ctx) == []


def test_suspect_goes_unverifiable_not_pass() -> None:
    """语义只能说“疑似”：降成无法核验并点出相似章节，不能替用户宣布覆盖了。"""
    ctx = CheckContext(
        score_items=[ScoreItemView(id=1, factor="报价合理性", page=12)],
        sections=[SectionView(id=1, title="投标分项报价表")],
        score_suspects={1: "「投标分项报价表」语义相近（相似度 0.68）"},
    )
    results = rule.evaluate(ctx)
    assert len(results) == 1
    assert results[0].state is State.UNVERIFIABLE
    assert "相似度 0.68" in (results[0].reason or "")
    assert "人工" in (results[0].reason or "")

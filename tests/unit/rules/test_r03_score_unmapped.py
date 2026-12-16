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
        score_items=[
            ScoreItemView(id=1, factor="施工方案", max_score=18),
            ScoreItemView(id=2, factor="业绩", max_score=5, page=55),
        ],
        sections=[SectionView(id=1, title="施工方案", score_item_ids=[1])],
    )
    results = rule.evaluate(ctx)
    assert len(results) == 1
    assert results[0].state is State.MUST_FIX
    assert "业绩" in results[0].message
    assert results[0].page == 55


def test_unscored_item_goes_unverifiable_not_must_fix() -> None:
    """没抽到分值的条目多半是否决条款/评审规则，不能判“缺章节”，要降成无法核验。"""
    ctx = CheckContext(
        score_items=[
            ScoreItemView(id=1, factor="施工方案", max_score=18),
            ScoreItemView(id=2, factor="报价唯一性", page=9),
        ],
        sections=[SectionView(id=1, title="施工方案", score_item_ids=[1])],
    )
    results = rule.evaluate(ctx)
    assert len(results) == 1
    assert results[0].state is State.UNVERIFIABLE
    assert "报价唯一性" in results[0].reason
    assert "分值" in results[0].reason
    assert "否决条款" in results[0].reason


def test_unscored_item_not_passed_even_with_suspect() -> None:
    """无分值优先按“没抽到分值”处理；即便有疑似章节也不替人宣布通过。"""
    ctx = CheckContext(
        score_items=[ScoreItemView(id=1, factor="报价的修正（如有）", page=12)],
        sections=[SectionView(id=1, title="投标分项报价表")],
        score_suspects={1: "「投标分项报价表」语义相近（相似度 0.70）"},
    )
    results = rule.evaluate(ctx)
    assert len(results) == 1
    assert results[0].state is State.UNVERIFIABLE
    assert "分值" in results[0].reason


def test_veto_and_rule_kinds_are_skipped() -> None:
    """抽取已分类：否决条款、评标程序说明不参与 R03，既不算缺章节也不算无法核验。"""
    ctx = CheckContext(
        score_items=[
            ScoreItemView(id=1, factor="施工组织设计", max_score=20),
            ScoreItemView(id=2, factor="报价唯一性", kind="veto", page=9),
            ScoreItemView(id=3, factor="评标程序", kind="rule", page=9),
        ],
        sections=[SectionView(id=1, title="施工组织设计", score_item_ids=[1])],
    )
    assert rule.evaluate(ctx) == []


def test_only_veto_items_is_unverifiable() -> None:
    """整张表只有否决条款/程序说明时，不能算 R03 通过，如实说没抽到评分项。"""
    ctx = CheckContext(
        score_items=[ScoreItemView(id=1, factor="形式评审", kind="veto")],
        sections=[SectionView(id=1, title="投标函")],
    )
    results = rule.evaluate(ctx)
    assert results[0].state is State.UNVERIFIABLE
    assert "未抽到评分项" in results[0].reason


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
        score_items=[ScoreItemView(id=1, factor="报价合理性", max_score=5, page=12)],
        sections=[SectionView(id=1, title="投标分项报价表")],
        score_suspects={1: "「投标分项报价表」语义相近（相似度 0.68）"},
    )
    results = rule.evaluate(ctx)
    assert len(results) == 1
    assert results[0].state is State.UNVERIFIABLE
    assert "相似度 0.68" in (results[0].reason or "")
    assert "人工" in (results[0].reason or "")

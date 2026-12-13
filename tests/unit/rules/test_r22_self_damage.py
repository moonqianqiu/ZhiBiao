from __future__ import annotations

from app.rules.base import State
from app.rules.catalog.r22_self_damage import rule
from app.rules.context import CheckContext, SectionView


def test_must_fix_on_self_damage_sentence() -> None:
    ctx = CheckContext(
        sections=[SectionView(id=3, title="项目业绩", body="我公司暂未参与同类水利项目，暂无相关业绩。")]
    )
    results = rule.evaluate(ctx)
    assert results[0].state is State.MUST_FIX
    assert results[0].section_id == 3
    assert "我公司" in (results[0].quote or "")


def test_pass_on_positive_wording() -> None:
    ctx = CheckContext(
        sections=[SectionView(id=3, title="项目业绩", body="近三年承担同类项目 5 项，均通过验收。")]
    )
    assert rule.evaluate(ctx) == []


def test_quoted_section_is_exempt() -> None:
    ctx = CheckContext(
        sections=[
            SectionView(
                id=4,
                title="投标人须知（照录）",
                body="投标人不具备资质的，投标无效。",
                source_tag="quoted",
            )
        ]
    )
    assert rule.evaluate(ctx) == []


def test_one_issue_per_section() -> None:
    ctx = CheckContext(
        sections=[SectionView(id=5, title="技术方案", body="本方案无法满足全部参数，且我公司无相关设备。")]
    )
    assert len(rule.evaluate(ctx)) == 1

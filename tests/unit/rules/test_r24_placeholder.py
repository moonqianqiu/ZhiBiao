from __future__ import annotations

from app.rules.base import State
from app.rules.catalog.r24_placeholder import rule
from app.rules.context import CheckContext, SectionView


def test_must_fix_on_placeholder() -> None:
    ctx = CheckContext(sections=[SectionView(id=2, title="投标函", body="我方报价为【待填写】元。")])
    results = rule.evaluate(ctx)
    assert results[0].state is State.MUST_FIX
    assert results[0].severity == "major"
    assert "【待填写】" in results[0].message


def test_detects_underscore_and_xxx() -> None:
    ctx = CheckContext(
        sections=[
            SectionView(id=1, title="法定代表人身份证明", body="姓名：XXX，职务：____"),
        ]
    )
    assert len(rule.evaluate(ctx)) == 1


def test_pass_when_clean() -> None:
    ctx = CheckContext(sections=[SectionView(id=2, title="投标函", body="我方报价为 2980000 元。")])
    assert rule.evaluate(ctx) == []


def test_quoted_section_not_exempt() -> None:
    ctx = CheckContext(
        sections=[SectionView(id=6, title="投标函格式", body="报价：______元", source_tag="quoted")]
    )
    assert rule.evaluate(ctx)[0].state is State.MUST_FIX

from __future__ import annotations

from app.rules.base import State
from app.rules.catalog.r01_required_section import rule
from app.rules.context import CheckContext, SectionView


def ctx(*titles: str, required: list[str] | None = None) -> CheckContext:
    return CheckContext(
        sections=[SectionView(id=i + 1, seq=i + 1, title=t) for i, t in enumerate(titles)],
        required_sections=required if required is not None else ["一、投标函及投标函附录", "二、法定代表人身份证明"],
    )


def test_pass_when_titles_match_without_serial_number() -> None:
    assert rule.evaluate(ctx("投标函及投标函附录", "法定代表人身份证明")) == []


def test_must_fix_when_one_section_missing() -> None:
    results = rule.evaluate(ctx("投标函"))
    assert len(results) == 1
    assert results[0].state is State.MUST_FIX
    assert results[0].severity == "blocker"
    assert "法定代表人身份证明" in results[0].message


def test_unverifiable_without_required_list() -> None:
    results = rule.evaluate(ctx("投标函", required=[]))
    assert results[0].state is State.UNVERIFIABLE
    assert "格式章" in (results[0].reason or "")

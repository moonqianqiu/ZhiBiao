from __future__ import annotations

from app.rules.base import State
from app.rules.catalog.r08_duration import rule
from app.rules.context import CheckContext, SectionView


def ctx(text: str) -> CheckContext:
    return CheckContext(sections=[SectionView(id=1, seq=1, title="进度计划", body=text)])


def test_phase_duration_is_not_treated_as_total_duration() -> None:
    body = (
        "本工程总工期为218日历天。施工准备期计划用时15日历天；"
        "主体施工期计划用时165日历天；设备安装调试期计划用时25日历天。"
    )
    assert rule.evaluate(ctx(body)) == []


def test_real_duration_conflict_still_flagged() -> None:
    results = rule.evaluate(ctx("本工程工期为218日历天。投标函中工期180日历天，请核对。"))
    assert results and results[0].state is State.MUST_FIX
    assert "218日历天" in results[0].message and "180日历天" in results[0].message
from __future__ import annotations

from app.core.repo import _map_locations
from app.rules.catalog.r21_signature import rule as r21
from app.rules.catalog.r24_placeholder import rule as r24
from app.rules.context import CheckContext, SectionView


def test_r21_lists_every_chapter() -> None:
    ctx = CheckContext(
        sections=[
            SectionView(id=11, title="投标函", body="投标人（盖章）：【待填写：单位名称及公章】"),
            SectionView(id=12, title="授权委托书", body="法定代表人（签字）：【待填写：签字】"),
            SectionView(id=13, title="技术方案", body="工期 90 天，人员 12 人。"),
        ]
    )
    result = r21.evaluate(ctx)[0]
    locs = result.locations or []
    assert [loc["section_id"] for loc in locs] == [11, 12]
    # 每条都带线索，页面才有东西显示在章节名后面
    assert all(loc["hint"] for loc in locs)


def test_r24_lists_every_chapter() -> None:
    ctx = CheckContext(
        sections=[
            SectionView(id=21, title="投标函", body="我方报价为【待填写】元。"),
            SectionView(id=22, title="附录", body="项目经理：________"),
        ]
    )
    locs = r24.evaluate(ctx)[0].locations or []
    assert [loc["section_id"] for loc in locs] == [21, 22]


def test_single_point_rule_has_no_locations() -> None:
    ctx = CheckContext(sections=[SectionView(id=1, title="投标函", body="报价 2980000 元。")])
    assert r21.evaluate(ctx) == []
    assert r24.evaluate(ctx) == []


def test_map_locations_keeps_only_known_sections() -> None:
    mapped = _map_locations(
        [{"section_id": 1, "hint": "a"}, {"section_id": 2, "hint": "b"}], {1: 101}
    )
    assert mapped == [{"section_id": 101, "hint": "a"}]


def test_map_locations_without_map_is_none() -> None:
    # CLI 直接 load 时没有映射表：宁可不出链接，也别存一个指错章节的 id
    assert _map_locations([{"section_id": 1, "hint": "a"}], None) is None
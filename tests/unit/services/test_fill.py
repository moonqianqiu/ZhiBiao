"""投标人资料 → 建议值：关键词匹配、置信度与签字提示。"""

from __future__ import annotations

from datetime import date

from app.services.fill import match_field, suggest
from app.services.placeholders import Placeholder


def _item(snippet: str, pattern: str = "____") -> Placeholder:
    return Placeholder(
        section_id=1,
        seq=1,
        title="投标函",
        pattern=pattern,
        location="段落 1",
        snippet=snippet,
        block_index=0,
    )


def test_match_field_prefers_longest_keyword() -> None:
    assert match_field("投标人名称（加盖公章）") == ("company_name", "投标人名称")
    assert match_field("统一社会信用代码：____") == ("credit_code", "统一社会信用代码")
    assert match_field("这里没有字段") == (None, None)


def test_suggest_uses_profile_and_facts() -> None:
    profile = {"company_name": "示例科技有限公司", "legal_rep": "张三", "address": "北京市海淀区"}
    facts = {"project_name": "普惠活动", "project_code": "HC-2026-01"}
    items = [
        _item("投标人名称：____"),
        _item("法定代表人（签字）：____"),
        _item("项目名称：____"),
        _item("项目编号：____"),
        _item("日期：____"),
        _item("地址：____"),
    ]

    got = suggest(items, profile, facts, today=date(2026, 12, 9))
    by_field = {s["field"]: s for s in got}

    assert by_field["company_name"]["value"] == "示例科技有限公司"
    assert by_field["company_name"]["confidence"] == "high"
    assert "盖章或签字" in by_field["legal_rep"]["note"]
    assert by_field["project_name"]["value"] == "普惠活动"
    assert by_field["project_code"]["value"] == "HC-2026-01"
    assert by_field["date"]["value"] == "2026-12-09"
    assert by_field["date"]["confidence"] == "low"
    assert by_field["address"]["confidence"] == "medium"


def test_suggest_skips_missing_values() -> None:
    got = suggest([_item("开户银行：____")], profile={}, facts={})
    assert got == []

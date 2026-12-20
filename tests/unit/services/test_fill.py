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


def test_match_field_supports_expanded_profile_and_facts() -> None:
    assert match_field("授权代表：____") == ("authorized_rep", "授权代表")
    assert match_field("办公地址：____") == ("office_address", "办公地址")
    assert match_field("资质证书编号：____") == ("qualification_no", "资质证书编号")
    assert match_field("计划工期：____") == ("duration", "计划工期")
    assert match_field("质量标准：____") == ("quality_standard", "质量标准")


def test_suggest_marks_source_and_extended_confidence() -> None:
    profile = {
        "authorized_rep": "李四",
        "qualification_no": "D31101TEST",
        "company_name": "示例科技有限公司",
    }
    facts = {"duration": "218 日历天", "scope": "施工图纸及工程量清单范围内的全部内容"}
    items = [
        _item("授权代表：____"),
        _item("资质证书编号：____"),
        _item("工期：____"),
        _item("招标范围：____"),
        _item("投标人名称：____"),
    ]

    got = {s["field"]: s for s in suggest(items, profile, facts, today=date(2026, 12, 9))}

    assert got["authorized_rep"]["value"] == "李四"
    assert got["authorized_rep"]["source"] == "bidder"
    assert got["authorized_rep"]["source_label"] == "投标人资料"
    assert got["authorized_rep"]["confidence"] == "high"
    assert got["qualification_no"]["value"] == "D31101TEST"
    assert got["duration"]["value"] == "218 日历天"
    assert got["duration"]["source"] == "tender"
    assert got["duration"]["source_label"] == "招标文件台账"
    assert got["duration"]["confidence"] == "high"
    assert got["scope"]["confidence"] == "medium"
    assert got["company_name"]["confidence"] == "high"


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


def test_match_field_at_distinguishes_legal_rep_and_authorized_agent() -> None:
    from app.services.fill import match_field_at

    legal = "本人____（姓名）系____（投标人名称）的法定代表人，现委托____（姓名）为我方代理人。"
    assert match_field_at(legal, "____", 0, offset=2)[0] == "legal_rep"
    assert match_field_at(legal, "____", 0, offset=legal.index("现委托") + 3)[0] == "authorized_rep"
    auth = "兹明确授权____为本次投标活动的合法代理人，代表我方处理相关事宜。"
    assert match_field_at(auth, "____", 0, offset=auth.index("____"))[0] == "authorized_rep"
    sign = "法定代表人（单位负责人）（签字或签章）：____"
    assert match_field_at(sign, "____", 0, offset=sign.index("____"))[0] == "legal_rep"
    rep = "法定代表人或授权代表（签字）：____"
    assert match_field_at(rep, "____", 0, offset=rep.index("____"))[0] == "authorized_rep"

"""待填清单：段落与表格里的占位符都能定位到章节和位置。"""

from __future__ import annotations

from types import SimpleNamespace

from app.services.placeholders import find_placeholders, replace_occurrence


def _section(blocks, section_id=7, seq=3, title="服务方案"):
    return SimpleNamespace(id=section_id, seq=seq, title=title, blocks=blocks)


def test_finds_text_and_table_placeholders() -> None:
    sections = [
        _section(
            [
                {"type": "text", "text": "项目经理为【待填写】，负责整体交付。"},
                {"type": "table", "rows": [["岗位", "姓名"], ["技术负责人", "待补充"]]},
            ]
        )
    ]

    found = find_placeholders(sections)

    assert [p.pattern for p in found] == ["【待填写】", "待补充"]
    assert found[0].location == "段落 1"
    assert found[1].location == "表格 第2行 第2列"
    assert found[0].section_id == 7
    assert "项目经理" in found[0].snippet


def test_bracket_hint_is_kept_as_one_token() -> None:
    sections = [_section([{"type": "text", "text": "投标人（盖章）：【待填写：单位名称及公章】"}])]

    found = find_placeholders(sections)

    assert len(found) == 1
    assert found[0].pattern == "【待填写：单位名称及公章】"


def test_ignores_clean_content_and_respects_limit() -> None:
    clean = [_section([{"type": "text", "text": "全部填写完成。"}])]
    assert find_placeholders(clean) == []

    noisy = [_section([{"type": "text", "text": "待填写 待补充"}], section_id=1)]
    assert len(find_placeholders(noisy, limit=1)) == 1

    repeated = [_section([{"type": "text", "text": "签字：____ 日期：____"}])]
    got = find_placeholders(repeated)
    # 每个空独立成一条，序号区分同一 pattern 的第几处
    assert [p.occurrence for p in got] == [0, 1]
    assert [p.kind for p in got] == ["sign", "date"]


def test_date_template_is_one_slot() -> None:
    sections = [_section([{"type": "text", "text": "日期：_____年______月______日"}])]
    found = find_placeholders(sections)

    assert len(found) == 1
    assert found[0].kind == "date"
    assert found[0].pattern == "_____年______月______日"
    assert found[0].context == "日期：_____年______月______日"


def test_multiple_blanks_in_same_paragraph_are_independent() -> None:
    sections = [_section([{"type": "text", "text": "本人____（姓名）系____公司的法定代表人"}])]
    found = find_placeholders(sections)

    assert [(p.pattern, p.occurrence) for p in found] == [("____", 0), ("____", 1)]
    assert all(p.kind == "text" for p in found)


def test_contiguous_underscores_are_one_blank() -> None:
    sections = [
        _section(
            [
                {"type": "text", "text": "投标人名称（加盖公章）：_________"},
                {"type": "text", "text": "日期：_____年______月______日"},
            ]
        )
    ]
    found = find_placeholders(sections)

    assert [p.pattern for p in found] == ["_________", "_____年______月______日"]
    assert [p.kind for p in found] == ["sign", "date"]


def test_replace_occurrence_only_touches_target() -> None:
    text = "甲方____，乙方____，丙方____"
    once = replace_occurrence(text, "____", "甲", 0)
    twice = replace_occurrence(once, "____", "乙", 1)
    assert twice == "甲方甲，乙方____，丙方乙"
    try:
        replace_occurrence(twice, "____", "不存在", 5)
    except RuntimeError as exc:
        assert "已不存在" in str(exc)
    else:
        raise AssertionError("越界 occurrence 应报错")


def test_empty_date_label_and_parenthesized_examples() -> None:
    sections = [
        _section(
            [
                {"type": "text", "text": "单位名称（盖章）：\n日期：\n"},
                {"type": "text", "text": "参加（单位名称）的（项目名称）投标，产品为（产品名称1）。"},
            ]
        )
    ]
    found = find_placeholders(sections)
    assert [p.pattern for p in found] == [
        "单位名称（盖章）：",
        "日期：",
        "（单位名称）",
        "（项目名称）",
        "（产品名称1）",
    ]
    assert [p.kind for p in found[:2]] == ["sign", "date"]
    assert found[0].offset == 0
    assert found[1].offset == len("单位名称（盖章）：\n")


def test_replace_with_offset_keeps_label_and_date_prefix() -> None:
    from app.services.placeholders import replace_occurrence

    text = "日期：年月日"
    assert replace_occurrence(text, "日期：年月日", "2026年12月20日", offset=0) == "日期：2026年12月20日"
    label = "单位名称（盖章）："
    assert replace_occurrence(label, label, "示例公司", offset=0) == "单位名称（盖章）：示例公司"
    assert replace_occurrence("日期：\n", "日期：", "2026年12月20日", offset=0) == "日期：2026年12月20日\n"
    try:
        replace_occurrence("日期：\n", "日期：", "2026年12月20日", offset=2)
    except RuntimeError as exc:
        assert "位置已变化" in str(exc)
    else:
        raise AssertionError("过期 offset 应报错")


def test_underscore_before_example_label_is_one_slot_and_idempotent() -> None:
    text = "清确认、提交、撤回、修改________________（项目名称）投标文件和处理有关事宜。"
    sections = [_section([{"type": "text", "text": text}])]
    found = find_placeholders(sections)

    assert len(found) == 1
    assert found[0].pattern == "________________（项目名称）"
    replaced = replace_occurrence(text, found[0].pattern, "某普惠活动项目", 0, found[0].offset)
    assert replaced == "清确认、提交、撤回、修改某普惠活动项目投标文件和处理有关事宜。"
    assert find_placeholders([_section([{"type": "text", "text": replaced}])]) == []

def test_empty_electronic_seal_label_classified_as_sign() -> None:
    sections = [_section([{"type": "text", "text": "投标人（企业电子章）："}])]
    found = find_placeholders(sections)
    assert len(found) == 1
    assert found[0].kind == "sign"
    assert found[0].pattern == "投标人（企业电子章）："


def test_empty_bidder_full_name_label_is_detected() -> None:
    sections = [_section([{"type": "text", "text": "投标人全称（加盖电子公章）："}])]
    found = find_placeholders(sections)
    assert len(found) == 1
    assert found[0].pattern == "投标人全称（加盖电子公章）："
    assert found[0].kind == "sign"


def test_empty_legal_rep_or_agent_label_with_halfwidth_paren_is_detected() -> None:
    sections = [
        _section(
            [
                {"type": "text", "text": "投标人(企业电子章)：\n法定代表人或委托代理人(签字或签章)："}
            ]
        )
    ]
    found = find_placeholders(sections)
    assert [p.pattern for p in found] == [
        "投标人(企业电子章)：",
        "法定代表人或委托代理人(签字或签章)：",
    ]
    assert all(p.kind == "sign" for p in found)

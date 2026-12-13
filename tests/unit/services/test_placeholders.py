"""待填清单：段落与表格里的占位符都能定位到章节和位置。"""

from __future__ import annotations

from types import SimpleNamespace

from app.services.placeholders import find_placeholders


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
    assert len(got) == 1
    assert got[0].count == 2

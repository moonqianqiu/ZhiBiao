"""章节→页码匹配：纯函数部分（不打 LibreOffice）。"""

from __future__ import annotations

from app.docx_in.pages import match_titles


def test_toc_hit() -> None:
    toc = [[1, "第一章 投标函", 3], [1, "第二章 报价", 5]]
    got = match_titles(["第一章 投标函", "第二章 报价"], ["", "", "", "", ""], toc)
    assert got == [3, 5]


def test_missing_title_does_not_eat_the_cursor() -> None:
    """自造标题（封面）不在书签里，不能因此把后面章节全漏掉。"""
    toc = [[1, "第一章 投标函", 3], [1, "第二章 报价", 5]]
    got = match_titles(["封面及未编号内容", "第一章 投标函", "第二章 报价"], [""] * 6, toc)
    assert got == [None, 3, 5]


def test_text_fallback_without_toc() -> None:
    pages = ["封面", "目录", "第一章投标函我方参加投标", "第二章报价投标总价"]
    got = match_titles(["第一章 投标函", "第二章 报价"], pages, [])
    assert got == [3, 4]


def test_duplicate_title_goes_to_later_page() -> None:
    pages = ["投标函", "别的内容", "投标函", ""]
    got = match_titles(["投标函", "投标函"], pages, [])
    assert got == [1, 3], "同名标题要按顺序往后找，不能都落在第一处"


def test_section_without_any_hit_is_none() -> None:
    got = match_titles(["查无此章"], ["甲", "乙"], [])
    assert got == [None]
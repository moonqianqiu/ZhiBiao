"""页码扫描：纯函数判定 + 对现有渲染 PDF 的集成校验。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.export.soffice import judge_footer_numbers, scan_footer_pages


def test_judge_clean_sequence() -> None:
    got = judge_footer_numbers([None, 1, 2, 3], 4)
    assert got["ok"] is True
    assert got["missing_pages"] == [1]
    assert got["first"] == 1 and got["last"] == 3


def test_judge_jump() -> None:
    got = judge_footer_numbers([None, 1, 2, 4], 4)
    assert got["ok"] is False
    assert got["jumps"] == ["第 4 页应为 3，实际 4"]


def test_judge_not_starting_at_one() -> None:
    got = judge_footer_numbers([None, 2, 3], 3)
    assert got["ok"] is False
    assert got["jumps"][0].startswith("首个页码是 2")


def test_judge_missing_in_middle() -> None:
    got = judge_footer_numbers([None, 1, None, 3], 4)
    assert got["ok"] is False
    assert got["missing_pages"] == [1, 3]


def test_judge_all_missing() -> None:
    got = judge_footer_numbers([None, None], 2)
    assert got["ok"] is False
    assert got["numbered"] == 0


@pytest.mark.skipif(
    not Path("demo/preview/S1_预览.pdf").exists(), reason="缺少 S1 渲染样本"
)
def test_scan_real_pdf_is_continuous() -> None:
    got = scan_footer_pages("demo/preview/S1_预览.pdf")
    assert got["page_count"] > 10
    assert got["ok"] is True
    assert got["first"] == 1

"""R19 页码核对的确定性用例。

扫描 PDF 那部分单独测：用一段已知页脚序列，验证“连续/跳号/缺页/无页码”四种判定。
"""

from __future__ import annotations

from app.rules.base import State
from app.rules.catalog import r19_page_number
from app.rules.context import CheckContext


def _ctx(**kwargs) -> CheckContext:
    return CheckContext(**kwargs)


def test_r19_never_exported_is_unverifiable() -> None:
    assert r19_page_number.rule.evaluate(_ctx())[0].state is State.UNVERIFIABLE


def test_r19_ok_passes() -> None:
    ctx = _ctx(
        export_check={
            "at": "2026-12-13",
            "numbered": 31,
            "first": 1,
            "last": 31,
            "missing_pages": [1],
            "jumps": [],
            "ok": True,
        }
    )
    assert r19_page_number.rule.evaluate(ctx) == []


def test_r19_jump_is_minor_fix() -> None:
    ctx = _ctx(
        export_check={
            "at": "2026-12-13",
            "numbered": 30,
            "first": 1,
            "last": 32,
            "missing_pages": [1],
            "jumps": ["第 12 页应为 11，实际 13"],
            "ok": False,
        }
    )
    result = r19_page_number.rule.evaluate(ctx)[0]
    assert result.state is State.MUST_FIX
    assert result.severity == "minor"
    assert "不连续" in result.message


def test_r19_no_number_at_all() -> None:
    ctx = _ctx(
        export_check={
            "at": "2026-12-13",
            "numbered": 0,
            "first": None,
            "last": None,
            "missing_pages": [1, 2, 3],
            "jumps": [],
            "ok": False,
        }
    )
    result = r19_page_number.rule.evaluate(ctx)[0]
    assert result.state is State.MUST_FIX
    assert "页码都没找到" in result.message


def test_r19_stale_after_content_change_is_unverifiable() -> None:
    ctx = _ctx(
        export_check={
            "stale": True,
            "previous_at": "2026-12-13",
            "stale_reason": "正文在导出后发生了变更",
        }
    )
    result = r19_page_number.rule.evaluate(ctx)[0]
    assert result.state is State.UNVERIFIABLE
    assert "重新导出" in (result.reason or "")
    assert "2026-12-13" in (result.reason or "")

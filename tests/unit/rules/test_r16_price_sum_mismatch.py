from __future__ import annotations

from app.rules.base import State
from app.rules.catalog.r16_price_sum_mismatch import rule
from app.rules.context import CheckContext, PriceView


def ctx(total: str | None, *items: str) -> CheckContext:
    return CheckContext(price=PriceView(total=total, items=list(items)))


def test_pass_when_sum_matches() -> None:
    assert rule.evaluate(ctx("3000000", "2000000", "1000000")) == []


def test_must_fix_when_sum_differs() -> None:
    results = rule.evaluate(ctx("3000000", "2000000", "900000"))
    assert results[0].state is State.MUST_FIX
    assert "2900000" in results[0].message.replace(",", "")


def test_pass_within_relative_tolerance() -> None:
    # 差 100 元，占比 0.0033%，在 0.5% 容差内
    assert rule.evaluate(ctx("3000000", "2000000", "1000100")) == []


def test_unverifiable_when_item_unparseable() -> None:
    results = rule.evaluate(ctx("3000000", "2000000", "详见清单"))
    assert results[0].state is State.UNVERIFIABLE
    assert "无法解析" in (results[0].reason or "")


def test_unverifiable_without_items() -> None:
    results = rule.evaluate(ctx("3000000"))
    assert results[0].state is State.UNVERIFIABLE

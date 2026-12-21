from __future__ import annotations

from app.rules.base import State
from app.rules.catalog.r15_price_over_cap import rule
from app.rules.context import CheckContext, FactView, PriceView


def ctx(cap: str, total: str | None, state: str = "ok") -> CheckContext:
    return CheckContext(
        facts={"price_cap": FactView(key="price_cap", value=cap, state=state, page=14)},
        price=PriceView(total=total) if total is not None else None,
    )


def test_must_fix_when_over_cap_beyond_tolerance() -> None:
    results = rule.evaluate(ctx("300万元", "3200000.00"))
    assert results[0].state is State.MUST_FIX
    assert results[0].severity == "blocker"
    assert "3200000" in results[0].message.replace(",", "")


def test_pass_when_equal_to_cap() -> None:
    assert rule.evaluate(ctx("300万元", "3000000.00 元")) == []


def test_pass_within_tolerance() -> None:
    # 300 万 × 1.02 = 306 万，305 万算通过
    assert rule.evaluate(ctx("300万元", "3050000")) == []


def test_unverifiable_when_cap_missing() -> None:
    results = rule.evaluate(ctx("", "3000000"))
    assert results[0].state is State.UNVERIFIABLE


def test_unverifiable_when_cap_state_not_ok() -> None:
    results = rule.evaluate(ctx("300万元", "3000000", state="unverifiable"))
    assert results[0].state is State.UNVERIFIABLE


def test_unverifiable_when_total_missing() -> None:
    results = rule.evaluate(ctx("300万元", None))
    assert results[0].state is State.UNVERIFIABLE
    assert "总价" in (results[0].reason or "")


def test_corrects_obvious_unit_typo_using_budget_fact() -> None:
    facts = {
        "budget": FactView(key="budget", value="333.370929", unit="万元", page=9),
        "price_cap": FactView(key="price_cap", value="333.370929", unit="元", page=9),
    }
    c = CheckContext(facts=facts, price=PriceView(total="3200000.00"))
    assert rule.evaluate(c) == []

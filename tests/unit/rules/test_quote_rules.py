"""R15/R16 报价类规则的确定性用例。"""

from __future__ import annotations

from app.checks.build import build_context
from app.rules.base import State
from app.rules.catalog import r15_price_over_cap, r16_price_sum_mismatch
from app.rules.context import CheckContext, FactView, PriceView


def _ctx(**kwargs) -> CheckContext:
    return CheckContext(**kwargs)


CAP = FactView(key="price_cap", value="300", unit="万元")


def test_r15_over_cap() -> None:
    ctx = _ctx(facts={"price_cap": CAP}, price=PriceView(total="3300000"))
    assert r15_price_over_cap.rule.evaluate(ctx)[0].state is State.MUST_FIX


def test_r15_within_cap() -> None:
    ctx = _ctx(facts={"price_cap": CAP}, price=PriceView(total="2980000"))
    assert r15_price_over_cap.rule.evaluate(ctx) == []


def test_r15_without_price_is_unknown() -> None:
    ctx = _ctx(facts={"price_cap": CAP})
    assert r15_price_over_cap.rule.evaluate(ctx)[0].state is State.UNVERIFIABLE


def test_r16_sum_mismatch() -> None:
    ctx = _ctx(price=PriceView(total="2980000", items=["活动执行费 1200000", "物资采购费 1000000"]))
    assert r16_price_sum_mismatch.rule.evaluate(ctx)[0].state is State.MUST_FIX


def test_r16_sum_ok() -> None:
    ctx = _ctx(price=PriceView(total="2980000", items=["活动执行费 1200000", "物资采购费 1780000"]))
    assert r16_price_sum_mismatch.rule.evaluate(ctx) == []


def test_r16_unparsable_item_is_unknown() -> None:
    ctx = _ctx(price=PriceView(total="2980000", items=["活动执行费 面议"]))
    assert r16_price_sum_mismatch.rule.evaluate(ctx)[0].state is State.UNVERIFIABLE


def test_build_context_prefers_quote_over_fact() -> None:
    extract = {
        "facts": [{"fact_key": "bid_price", "value": "1", "unit": "元", "state": "ok"}],
        "formats": [],
        "scores": [],
        "rejects": [],
    }
    ctx = build_context(
        extract,
        {"sections": []},
        {"sections": []},
        quote={"total": "2980000", "items": ["活动执行费 1200000"]},
    )
    assert ctx.price is not None
    assert ctx.price.total == "2980000"
    assert ctx.price.items == ["活动执行费 1200000"]

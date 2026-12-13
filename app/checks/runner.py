"""检查执行器：跑规则、兜异常、算统计。

任何规则抛异常都不许让整个检查崩——那一条记 unverifiable 并写清异常类型。
"""

from __future__ import annotations

from collections import Counter

from pydantic import BaseModel, Field

from app.rules.base import Rule, RuleResult, State
from app.rules.context import CheckContext
from app.rules.registry import all_rules


class CheckReport(BaseModel):
    results: list[RuleResult] = Field(default_factory=list)
    stats: dict[str, int] = Field(default_factory=dict)

    @property
    def blockers(self) -> list[RuleResult]:
        return [r for r in self.results if r.state is State.MUST_FIX and r.severity == "blocker"]

    @property
    def can_export(self) -> bool:
        return not self.blockers


def run_checks(ctx: CheckContext, rules: list[Rule] | None = None) -> CheckReport:
    rules = rules if rules is not None else all_rules()
    results: list[RuleResult] = []

    for rule in rules:
        try:
            produced = rule.evaluate(ctx)
        except Exception as exc:  # noqa: BLE001 - 规则异常统一降级
            produced = [
                RuleResult(
                    rule_id=rule.id,
                    state=State.UNVERIFIABLE,
                    severity="minor",
                    message="规则执行异常",
                    reason=f"{type(exc).__name__}: {exc}",
                )
            ]
        if not produced:
            produced = [
                RuleResult(rule_id=rule.id, state=State.PASS, severity=rule.severity, message="通过")
            ]
        results.extend(produced)

    states = Counter(r.state.value for r in results)
    return CheckReport(
        results=results,
        stats={
            "rules": len(rules),
            "checks": len(results),
            "pass": states.get("pass", 0),
            "must_fix": states.get("must_fix", 0),
            "unverifiable": states.get("unverifiable", 0),
            "blocker": sum(1 for r in results if r.state is State.MUST_FIX and r.severity == "blocker"),
        },
    )

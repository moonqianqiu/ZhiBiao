"""规则基类与三态结果。

约定：
- 规则返回空列表 = 通过。runner 会补一条 pass 记录，规则里不用自己写"通过"。
- 返回 must_fix 才代表"这条规则查出问题了"。
- 返回 unverifiable 必须给 reason，否则模型校验直接报错（不把"算不准"混成通过）。
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal, Protocol

from pydantic import BaseModel, model_validator


class State(str, Enum):
    PASS = "pass"
    MUST_FIX = "must_fix"
    UNVERIFIABLE = "unverifiable"


Severity = Literal["blocker", "major", "minor"]


class RuleResult(BaseModel):
    rule_id: str
    state: State
    severity: Severity = "major"
    section_id: int | None = None
    page: int | None = None
    quote: str | None = None
    message: str = ""
    suggestion: str | None = None
    reason: str | None = None
    # 聚合型规则（R21/R24）命中多处时，逐处的章节与线索放在这里：
    # [{section_id, hint}]。message 只是给人读的一句话，位置要靠它才能点得到。
    locations: list[dict[str, Any]] | None = None

    @model_validator(mode="after")
    def _unverifiable_needs_reason(self) -> RuleResult:
        if self.state is State.UNVERIFIABLE and not self.reason:
            raise ValueError("unverifiable 必须说明原因")
        return self


class Rule(Protocol):
    id: str
    title: str
    severity: Severity

    def evaluate(self, ctx: object) -> list[RuleResult]: ...


def fix(
    rule_id: str,
    message: str,
    *,
    severity: Severity = "major",
    section_id: int | None = None,
    page: int | None = None,
    quote: str | None = None,
    suggestion: str | None = None,
    locations: list[dict[str, Any]] | None = None,
) -> RuleResult:
    return RuleResult(
        rule_id=rule_id,
        state=State.MUST_FIX,
        severity=severity,
        section_id=section_id,
        page=page,
        quote=quote,
        message=message,
        suggestion=suggestion,
        locations=locations,
    )


def unknown(rule_id: str, reason: str, *, section_id: int | None = None) -> RuleResult:
    return RuleResult(
        rule_id=rule_id,
        state=State.UNVERIFIABLE,
        severity="minor",
        section_id=section_id,
        message="无法判定",
        reason=reason,
    )

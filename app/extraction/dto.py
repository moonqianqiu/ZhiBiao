"""抽取阶段的 DTO。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

FactKey = Literal[
    "project_name",
    "project_code",
    "tenderer",
    "agency",
    "budget",
    "price_cap",
    "duration",
    "bid_validity",
    "deposit",
    "deadline",
    "site",
    "scope",
    "quality_standard",
    "qualification_summary",
    "contact",
]

FACT_KEYS: tuple[str, ...] = (
    "project_name",
    "project_code",
    "tenderer",
    "agency",
    "budget",
    "price_cap",
    "duration",
    "bid_validity",
    "deposit",
    "deadline",
    "site",
    "scope",
    "quality_standard",
    "qualification_summary",
    "contact",
)

FactState = Literal["ok", "unverifiable"]

# 评标办法里的三种行：按分值打分的评分项 / 通过不通过的否决条款 / 评标程序说明。
# 老数据没有这个字段，一律当 "score"（R03 会再用“有没有分值”兜底）。
ScoreKind = Literal["score", "veto", "rule"]
SCORE_KINDS: tuple[str, ...] = ("score", "veto", "rule")


class FactItem(BaseModel):
    fact_key: FactKey
    value: str
    unit: str | None = None
    page: int | None = None
    source_quote: str | None = None
    state: FactState = "ok"


class ScoreItemDTO(BaseModel):
    seq: int = 0
    kind: ScoreKind = "score"
    factor: str
    standard: str = ""
    max_score: float | None = None
    page: int | None = None
    source_quote: str | None = None


class RejectItemDTO(BaseModel):
    clause: str
    kind: Literal["reject", "compliance"] = "reject"
    stage: Literal["opening", "evaluation"] = "evaluation"
    page: int | None = None
    source_quote: str | None = None


class FormatItem(BaseModel):
    title: str
    requirement: str = ""
    page: int | None = None


class FactSet(BaseModel):
    facts: list[FactItem] = Field(default_factory=list)
    scores: list[ScoreItemDTO] = Field(default_factory=list)
    rejects: list[RejectItemDTO] = Field(default_factory=list)
    formats: list[FormatItem] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    def fact(self, key: str) -> FactItem | None:
        for f in self.facts:
            if f.fact_key == key and f.state == "ok":
                return f
        return None

    def stats(self) -> dict[str, int]:
        return {
            "facts": len(self.facts),
            "facts_ok": sum(1 for f in self.facts if f.state == "ok"),
            "scores": len(self.scores),
            "rejects": len(self.rejects),
            "formats": len(self.formats),
        }

"""规则的只读上下文。

设计上刻意与 ORM 解耦：调用方（service 层）负责查库、组装成这些视图，
规则层只认视图。这样单测可以直接构造，不需要数据库。
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field


class FactView(BaseModel):
    key: str
    value: str = ""
    unit: str | None = None
    state: str = "ok"
    page: int | None = None

    @property
    def amount_text(self) -> str:
        """金额类事实：数值和单位在台账里是分开存的，拼回去再解析。"""
        if self.unit and self.unit not in self.value:
            return f"{self.value}{self.unit}"
        return self.value


class SectionView(BaseModel):
    id: int
    seq: int = 0
    title: str
    body: str = ""
    strategy: str = "llm"
    target_words: int = 800
    source_tag: str | None = None
    word_count: int = 0
    score_item_ids: list[int] = Field(default_factory=list)

    @property
    def is_quoted(self) -> bool:
        return self.source_tag == "quoted"


class ScoreItemView(BaseModel):
    id: int
    seq: int = 0
    kind: str = "score"  # score | veto | rule；老数据/未分类一律 score，靠 max_score 兜底
    factor: str
    standard: str = ""
    max_score: Decimal | None = None
    page: int | None = None


class PriceView(BaseModel):
    """标书里的报价。items 是分项报价，total 是投标函总价。"""

    total: str | None = None
    items: list[str] = Field(default_factory=list)


class PerformanceView(BaseModel):
    name: str = ""
    amount: str = ""
    completed_at: str = ""
    proof: str = ""


class PersonView(BaseModel):
    name: str = ""
    role: str = ""
    cert_no: str = ""
    cert_expiry: str = ""


class TechParamView(BaseModel):
    item: str = ""
    required: str = ""
    offered: str = ""
    deviation: str = "unknown"  # none | positive | negative | unknown


class CheckContext(BaseModel):
    facts: dict[str, FactView] = Field(default_factory=dict)
    sections: list[SectionView] = Field(default_factory=list)
    score_items: list[ScoreItemView] = Field(default_factory=list)
    reject_items: list[dict[str, Any]] = Field(default_factory=list)
    required_sections: list[str] = Field(default_factory=list)
    price: PriceView | None = None
    performances: list[PerformanceView] = Field(default_factory=list)
    personnel: list[PersonView] = Field(default_factory=list)
    tech_params: list[TechParamView] = Field(default_factory=list)
    export_check: dict[str, Any] | None = None
    template: dict[str, Any] | None = None
    # 评分项 id → 一句人话（“与第 X 章相似度 0.68”）。只为体检服务：
    # 向量只能给出“疑似覆盖”，不能当命中，R03 据此降为“无法核验”。
    score_suspects: dict[int, str] = Field(default_factory=dict)
    # 页面里检出红色印章的章节 id（本地像素识别，R21 用它抵消“没盖章”的误报）
    sealed_section_ids: list[int] = Field(default_factory=list)

    def fact(self, key: str) -> FactView | None:
        f = self.facts.get(key)
        if f is None or f.state != "ok":
            return None
        return f

    def fact_value(self, key: str) -> str | None:
        f = self.fact(key)
        return f.value if f else None

    def full_text(self) -> str:
        return "\n".join(s.title + "\n" + s.body for s in self.sections)


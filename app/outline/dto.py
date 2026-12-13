"""大纲的数据模型。

id 现在是生成时的序号（1..n），落库时会换成 sections 表主键；
score_item_ids 保存的是招标文件评分项的 id（抽取阶段的 seq）。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Strategy = Literal["quoted", "template", "placeholder", "llm", "heading"]


class OutlineSection(BaseModel):
    id: int
    seq: int
    title: str
    strategy: Strategy = "llm"
    target_words: int = 800
    score_item_ids: list[int] = Field(default_factory=list)
    source: str | None = None
    source_page: int | None = None
    reason: str | None = None


class OutlineResult(BaseModel):
    sections: list[OutlineSection] = Field(default_factory=list)
    mapping: dict[int, int] = Field(default_factory=dict)  # 评分项 id → 章节 id
    domain: str = "工程"
    stats: dict[str, float | int] = Field(default_factory=dict)

    def mapping_rate(self) -> float:
        total = self.stats.get("eligible", 0)
        if not total:
            return 1.0
        return self.stats.get("mapped", 0) / total

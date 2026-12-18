"""生成结果的数据模型。

status 只有四种，前端和规则都只认这四种，不自己发挥：
- ok：可直接用
- degraded：生成了但缺料（例如 quoted 章没拿到原文、模板章有缺字段）
- short：字数不足，需要补写
- failed：命中禁用词或调用失败，必须重写
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Status = Literal["ok", "degraded", "short", "failed"]


class SectionDraft(BaseModel):
    id: int
    seq: int
    title: str
    strategy: str
    body: str = ""
    word_count: int = 0
    status: Status = "ok"
    warnings: list[str] = Field(default_factory=list)
    elapsed_ms: int = 0
    # 结构化内容：段落与表格按顺序排列，docx 导出只认这个
    blocks: list[dict] = Field(default_factory=list)
    # 写作时引用的企业素材快照，供页面展示来源
    citations: list[dict] = Field(default_factory=list)


class GenerateResult(BaseModel):
    sections: list[SectionDraft] = Field(default_factory=list)
    stats: dict[str, float | int] = Field(default_factory=dict)

    def has_failed(self) -> bool:
        return any(s.status == "failed" for s in self.sections)

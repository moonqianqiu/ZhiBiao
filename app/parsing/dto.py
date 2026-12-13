"""解析阶段的 DTO：阶段的输入输出只走这些模型。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

DetectBy = Literal["bookmark", "regex", "font", "page"]


class TableBlock(BaseModel):
    index: int
    start_page: int
    end_page: int
    ncols: int
    rows: list[list[str]] = Field(default_factory=list)
    top: float = 0.0  # 页内纵向位置，用于和文字块排序
    bbox: list[float] | None = None  # [x0, top, x1, bottom]


class Block(BaseModel):
    """页内内容块。text / table 二选一，按 top 顺序还原阅读顺序。"""

    type: Literal["text", "table"]
    text: str = ""
    table_index: int | None = None
    top: float = 0.0


class ParsedPage(BaseModel):
    page_no: int
    text: str = ""
    tables: list[TableBlock] = Field(default_factory=list)
    blocks: list[Block] = Field(default_factory=list)


class ParsedSection(BaseModel):
    seq: int
    level: int = 1
    title: str
    start_page: int
    end_page: int
    detect_by: DetectBy = "regex"


class ParsedTender(BaseModel):
    source: str
    page_count: int
    pages: list[ParsedPage] = Field(default_factory=list)
    sections: list[ParsedSection] = Field(default_factory=list)
    toc_pages: list[int] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    def section_titles(self) -> list[str]:
        return [s.title for s in self.sections]

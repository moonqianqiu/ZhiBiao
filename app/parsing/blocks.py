"""把一页拆成"文字块 / 表格"的有序序列。

为什么要这个：原来 pages.text 和 pages.tables 是两套平行数据，导出时只能
把整页文字照录、表格全丢。有了 blocks，照录章才能按阅读顺序还原
"段落—表格—段落"。

排序靠 PDF 的纵向坐标：文字块用 pymupdf 的 bbox，表格用 pdfplumber 的 bbox，
统一按 top 排序；落在表格 bbox 里的文字块丢弃（那是表格单元格的文字，
再输出一遍就重复了）。
"""

from __future__ import annotations

import re

import pymupdf

from app.parsing.dto import Block, TableBlock

_WATERMARK = re.compile(r"[0-9a-f]{16,}")
_PAGE_NO = re.compile(r"^\s*[-－—]?\s*\d{1,4}\s*[-－—]?\s*$")


def _clean_line(text: str) -> str:
    lines = []
    for line in text.split("\n"):
        s = line.strip()
        if not s:
            continue
        if _WATERMARK.search(s):
            continue
        lines.append(s)
    return "".join(lines)


def _inside(block: tuple, bbox: list[float]) -> bool:
    x0, y0, x1, y1 = block[0], block[1], block[2], block[3]
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    bx0, by0, bx1, by1 = bbox
    return bx0 - 2 <= cx <= bx1 + 2 and by0 - 2 <= cy <= by1 + 2


def build_page_blocks(page: pymupdf.Page, tables: list[TableBlock]) -> list[Block]:
    boxes = [t for t in tables if t.bbox]
    height = page.rect.height

    items: list[tuple[float, Block]] = []
    for b in page.get_text("blocks"):
        if b[6] != 0:  # 图片类块先跳过
            continue
        if any(_inside(b, t.bbox) for t in boxes if t.bbox):
            continue
        text = _clean_line(b[4])
        if not text:
            continue
        if _PAGE_NO.match(text) and b[1] > height * 0.85:
            continue
        items.append((b[1], Block(type="text", text=text, top=round(b[1], 1))))

    for t in boxes:
        items.append((t.top, Block(type="table", table_index=t.index, top=t.top)))

    return [blk for _, blk in sorted(items, key=lambda x: x[0])]

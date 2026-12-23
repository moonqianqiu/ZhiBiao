"""表格抽取：pdfplumber 取单元格，按页顺序拼接跨页表。"""

from __future__ import annotations

from pathlib import Path

import pdfplumber

from app.parsing.dto import TableBlock


def _cell(v: object) -> str:
    if v is None:
        return ""
    return str(v).replace("\n", " ").strip()


def _keep(obj: dict) -> bool:
    """滤掉灰色水印字符：水印是 50% 灰、字号偏大，混在表格单元格里会把数字搅乱。"""
    if "text" not in obj:
        return True
    color = obj.get("non_stroking_color")
    if not color or not isinstance(color, (list, tuple)) or len(color) < 3:
        return True
    r, g, b = (float(c) for c in color[:3])
    return not (abs(r - g) < 0.05 and abs(g - b) < 0.05 and 0.25 < r < 0.95)


def _same_header(a: list[str], b: list[str]) -> bool:
    if len(a) != len(b):
        return False

    def _norm(xs: list[str]) -> list[str]:
        return [x.replace(" ", "") for x in xs]

    return _norm(a) == _norm(b)


def _is_mergeable(prev: TableBlock, cur_page: int, cur_cols: int, cur_rows: list[list[str]]) -> bool:
    if cur_page != prev.end_page + 1:
        return False
    if cur_cols != prev.ncols or not prev.rows or not cur_rows:
        return False
    return _same_header(prev.rows[0], cur_rows[0])


def extract_tables(pdf_path: Path) -> tuple[list[TableBlock], list[str]]:
    tables: list[TableBlock] = []
    warnings: list[str] = []
    try:
        with pdfplumber.open(str(pdf_path)) as pdf:
            for page in pdf.pages:
                try:
                    page = page.filter(_keep)
                    found = page.find_tables()
                except Exception as exc:  # noqa: BLE001 - 单页表格失败不拖垮整份文件
                    warnings.append(f"page {page.page_number}: {exc}")
                    continue
                for found_table in found:
                    rows = [[_cell(c) for c in row] for row in found_table.extract()]
                    rows = [r for r in rows if any(r)]
                    if len(rows) < 2:
                        continue
                    cols = max(len(r) for r in rows)
                    rows = [r + [""] * (cols - len(r)) for r in rows]
                    bbox = [round(float(v), 1) for v in found_table.bbox]
                    block = TableBlock(
                        index=len(tables),
                        start_page=page.page_number,
                        end_page=page.page_number,
                        ncols=cols,
                        rows=rows,
                        top=bbox[1],
                        bbox=bbox,
                    )
                    if tables and _is_mergeable(tables[-1], page.page_number, cols, rows):
                        tables[-1].rows.extend(rows[1:])
                        tables[-1].end_page = page.page_number
                    else:
                        tables.append(block)
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"tables_failed: {exc}")
    return tables, warnings

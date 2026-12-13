"""PDF 读取与解析编排：输入文件路径，输出 ParsedTender。"""

from __future__ import annotations

from pathlib import Path

import pymupdf

from app.config import Settings
from app.parsing.blocks import build_page_blocks
from app.parsing.clean import clean_pages, normalize_line, repeated_lines
from app.parsing.dto import ParsedPage, ParsedTender
from app.parsing.sections import detect_sections
from app.parsing.tables import extract_tables

TEXT_FLAGS = pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_DEHYPHENATE


def read_pages(doc: pymupdf.Document) -> list[str]:
    return [page.get_text("text", flags=TEXT_FLAGS) or "" for page in doc]


def parse_tender(pdf_path: str | Path, cfg: Settings, with_tables: bool = True) -> ParsedTender:
    path = Path(pdf_path)
    if not path.exists():
        raise FileNotFoundError(path)

    doc = pymupdf.open(str(path))
    try:
        raw = read_pages(doc)
        cleaned, warnings, toc_pages = clean_pages(raw, cfg)
        repeated = repeated_lines(raw, cfg)

        text_chars = sum(len(t.strip()) for t in cleaned)
        if text_chars < doc.page_count * 30:
            warnings.append("scanned_unsupported: 文本层过少，疑似扫描件")

        sections, sec_warnings = detect_sections(doc, cleaned, toc_pages, cfg)
        warnings.extend(sec_warnings)

        tables, table_warnings = ([], [])
        if with_tables:
            tables, table_warnings = extract_tables(path)
            warnings.extend(table_warnings)

        pages = [
            ParsedPage(page_no=i + 1, text=cleaned[i], tables=[])
            for i in range(doc.page_count)
        ]
        _attach_tables(pages, tables)

        for page in pages:
            page.blocks = [
                b
                for b in build_page_blocks(doc[page.page_no - 1], page.tables)
                if not (b.type == "text" and normalize_line(b.text) in repeated)
            ]

        return ParsedTender(
            source=str(path),
            page_count=doc.page_count,
            pages=pages,
            sections=sections,
            toc_pages=toc_pages,
            warnings=warnings,
        )
    finally:
        doc.close()


def _attach_tables(pages: list[ParsedPage], tables) -> None:
    by_page: dict[int, list] = {}
    for t in tables:
        for p in range(t.start_page, t.end_page + 1):
            by_page.setdefault(p, []).append(t)
    for page in pages:
        page.tables = by_page.get(page.page_no, [])

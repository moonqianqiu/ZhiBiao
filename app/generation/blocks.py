"""把页块序列变成章块序列。

照录章最怕两件事：标题重复（章标题又一次出现在正文第一行）、表格跨页重复。
这里一并处理：开头的同名文字块丢掉；表格已经跨页合并过的，下一页不再重复搬运。
"""

from __future__ import annotations

import re

_SERIAL = re.compile(r"^[（(]?[一二三四五六七八九十\d]+[)）.、]?\s*")
_TABLE_SEP = " | "


def _norm(text: str) -> str:
    return re.sub(r"[\s　]", "", _SERIAL.sub("", text or ""))


def blocks_to_text(blocks: list[dict]) -> str:
    parts: list[str] = []
    for b in blocks:
        if b.get("type") == "table":
            for row in b.get("rows", []):
                parts.append(_TABLE_SEP.join(cell or "" for cell in row))
        else:
            parts.append(b.get("text", ""))
    return "\n".join(p for p in parts if p)


def page_to_blocks(page: dict, tables: dict[int, dict], title: str) -> list[dict]:
    out: list[dict] = []
    for b in page.get("blocks", []):
        if b.get("type") == "text":
            text = (b.get("text") or "").strip()
            if not text:
                continue
            if not out and _norm(text) == _norm(title):
                continue  # 章标题已经在 Heading 里，正文不再重复
            out.append({"type": "text", "text": text})
        else:
            t = tables.get(b.get("table_index"))
            if not t:
                continue
            out.append({"type": "table", "rows": t.get("rows", [])})
    return out


def quoted_blocks(sec_title: str, page_no: int, pages: dict[int, dict], tables: dict[int, dict]) -> list[dict]:
    """取该页内容；太短且没有跨页表时，续上下一页。"""
    page = pages.get(page_no)
    if not page:
        return []
    blocks = page_to_blocks(page, tables, sec_title)
    has_continuing_table = any(
        b.get("type") == "table" and (tables.get(b.get("table_index")) or {}).get("end_page", 0) > page_no
        for b in page.get("blocks", [])
    )
    if len(blocks_to_text(blocks)) < 200 and not has_continuing_table:
        nxt = pages.get(page_no + 1)
        if nxt:
            blocks += page_to_blocks(nxt, tables, sec_title)
    return blocks


def split_paragraphs(body: str) -> list[dict]:
    """模型正文按空行拆段；没有空行时按换行拆。"""
    raw = [p.strip() for p in re.split(r"\n\s*\n", body.strip())]
    paras = [p for p in raw if p]
    if len(paras) <= 1:
        paras = [p.strip() for p in body.split("\n") if p.strip()]
    return [{"type": "text", "text": p.replace("\n", "")} for p in paras]

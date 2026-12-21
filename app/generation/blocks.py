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


_UNCLOSED_PAREN = re.compile(r"（[\u4e00-\u9fa5]{1,4}$")
_PAREN_COMPLETION = re.compile(r"^[\u4e00-\u9fa5]{0,4}）")
_STRAY_NOTE_NO = re.compile(r"^\d+[，,、]?$")
_NUMBERED_ITEM = re.compile(r"^\s*\d+[.．、]\s*")


def tidy_quoted_blocks(blocks: list[dict]) -> list[dict]:
    """整理照录表格类段落的 PDF 拆行与重复声明项，避免回填后出现断句或重复项。"""
    merged: list[dict] = []
    index = 0
    while index < len(blocks):
        block = blocks[index]
        if block.get("type") != "text":
            merged.append(dict(block))
            index += 1
            continue
        text = str(block.get("text") or "").strip()
        prev_text = str(merged[-1].get("text") or "") if merged and merged[-1].get("type") == "text" else ""
        nxt_text = ""
        if index + 1 < len(blocks) and blocks[index + 1].get("type") == "text":
            nxt_text = str(blocks[index + 1].get("text") or "").strip()
        # PDF 脚注编号插进占位标签中间：“（企业” + “1，” + “名称）”
        if _STRAY_NOTE_NO.match(text) and _UNCLOSED_PAREN.search(prev_text) and _PAREN_COMPLETION.match(nxt_text):
            index += 1
            continue
        if prev_text and _UNCLOSED_PAREN.search(prev_text) and _PAREN_COMPLETION.match(text):
            merged[-1] = {"type": "text", "text": prev_text + text}
            index += 1
            continue
        if prev_text.endswith("万元") and text.startswith("属于（中型企业"):
            merged[-1] = {"type": "text", "text": prev_text + "，" + text}
            index += 1
            continue
        if prev_text.endswith("属") and text.startswith("于（中型企业"):
            merged[-1] = {"type": "text", "text": prev_text + text}
            index += 1
            continue
        merged.append({"type": "text", "text": text} if text else dict(block))
        index += 1

    deduped: list[dict] = []
    seen_items: set[str] = set()
    skip_ellipsis = False
    for block in merged:
        text = str(block.get("text") or "").strip() if block.get("type") == "text" else ""
        if skip_ellipsis and text == "……":
            skip_ellipsis = False
            continue
        skip_ellipsis = False
        if block.get("type") == "text" and _NUMBERED_ITEM.match(text) and "从业人员" in text and "制造商为" in text:
            signature = _NUMBERED_ITEM.sub("", text)
            if signature in seen_items:
                skip_ellipsis = True
                continue
            seen_items.add(signature)
        deduped.append(dict(block))
    return deduped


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


def find_page_by_title(title: str, pages: dict[int, dict]) -> int | None:
    """在解析页里定位某个表单/格式标题所在页码；跳过目录页。"""
    target = _norm(title)
    if not target:
        return None
    for page_no in sorted(pages):
        page = pages[page_no]
        text = str(page.get("text") or "")
        if text.count("....") >= 2 or text.count("……") >= 2:
            continue
        for block in (page.get("blocks") or [])[:5]:
            if block.get("type") != "text":
                continue
            normalized = _norm(block.get("text") or "")
            if normalized == target or (
                len(normalized) <= len(target) + 16 and target in normalized
            ):
                return int(page_no)
    return None


# 下一页开头若是这些标题，说明已经是另一份格式/章节，不能再把整页续进当前照录章。
_NEW_FORM_TITLE = re.compile(
    r"^\s*(?:(?:格式|附件)\s*[一二三四五六七八九十百零〇\d]+(?:[-－—_]\d+)?[：:、.．\s]|"
    r"第\s*[一二三四五六七八九十百零〇\d]+\s*[章节]|"
    r"[（(]\s*[一二三四五六七八九十百]+\s*[）)]\s*\S)"
)


def _page_starts_new_form(page: dict, current_title: str) -> bool:
    """下一页前几行是否出现了另一个格式/章节标题（如「格式三：授权委托书」）。"""
    current = _norm(current_title)
    for block in (page.get("blocks") or [])[:3]:
        if block.get("type") != "text":
            continue
        text = str(block.get("text") or "").strip()
        if not text:
            continue
        norm = _norm(text)
        if current and (norm == current or current in norm or norm in current):
            continue
        if _NEW_FORM_TITLE.match(text):
            return True
    return False


def quoted_blocks(
    sec_title: str,
    page_no: int,
    pages: dict[int, dict],
    tables: dict[int, dict],
    *,
    stop_pages: set[int] | None = None,
) -> list[dict]:
    """取该页内容；单页过短时才续下一页，且下一页不能是另一份格式/章节的起始页。"""
    page = pages.get(page_no)
    if not page:
        return []
    blocks = page_to_blocks(page, tables, sec_title)
    has_continuing_table = any(
        b.get("type") == "table" and (tables.get(b.get("table_index")) or {}).get("end_page", 0) > page_no
        for b in page.get("blocks", [])
    )
    next_no = page_no + 1
    next_page = pages.get(next_no)
    if (
        len(blocks_to_text(blocks)) < 200
        and not has_continuing_table
        and next_page is not None
        and next_no not in (stop_pages or set())
        and not _page_starts_new_form(next_page, sec_title)
    ):
        blocks += page_to_blocks(next_page, tables, sec_title)
    return tidy_quoted_blocks(blocks)


def split_paragraphs(body: str) -> list[dict]:
    """正文按行拆成段落块：保留小标题、编号行与正文之间的换行，避免导出后粘连。"""
    return [{"type": "text", "text": line.strip()} for line in (body or "").splitlines() if line.strip()]

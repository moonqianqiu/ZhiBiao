"""章节识别：书签 → 正则 → 字号 → 按页，四级兜底。

只做"切章"，不做语义判断；切错的代价靠大纲可手工修正来兜。
"""

from __future__ import annotations

import re
from statistics import median

import pymupdf

from app.config import Settings
from app.parsing.dto import ParsedSection

CH_VOLUME = re.compile(r"^第\s*([一二三四五六七八九十百]+)\s*[卷篇]\s*[、.．:：]?\s*(.*)$")
CH_CHAPTER_CN = re.compile(r"^第\s*([一二三四五六七八九十百]+)\s*章\s*[、.．:：]?\s*(.*)$")
CH_CHAPTER_NUM = re.compile(r"^第\s*(\d+)\s*章\s*[、.．:：]?\s*(.*)$")
CH_APPENDIX = re.compile(r"^附\s*[件录]\s*[一二三四五六七八九十\d]*\s*[、.．:：]?\s*(.*)$")
SENTENCE_END = re.compile(r"[。；;，,、]$")

_CN_DIGITS = {
    "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
    "百": 100,
}


def _cn_to_int(text: str) -> int | None:
    if not text:
        return None
    if text.isdigit():
        return int(text)
    if text == "十":
        return 10
    if "十" in text:
        head, _, tail = text.partition("十")
        tens = _CN_DIGITS.get(head, 1) if head else 1
        ones = _CN_DIGITS.get(tail, 0) if tail else 0
        return tens * 10 + ones
    if len(text) == 1:
        return _CN_DIGITS.get(text)
    return None


def _clean_title(raw: str) -> str:
    return re.sub(r"\s+", " ", raw).strip(" 　\t:：、.．")


def _match_heading(line: str) -> tuple[int, str, int | None] | None:
    """返回 (层级, 标题, 编号)；编号用于过滤正文里的"见第五章"式引用。"""
    for pattern in (CH_VOLUME, CH_CHAPTER_CN, CH_CHAPTER_NUM):
        m = pattern.match(line)
        if m:
            return 1, _clean_title(m.group(2) or ""), _cn_to_int(m.group(1))
    m = CH_APPENDIX.match(line)
    if m:
        return 1, _clean_title(m.group(1) or ""), None
    return None


def _finalize(sections: list[ParsedSection], page_count: int) -> list[ParsedSection]:
    """按页排序、同页去重、重算 end_page，保证 start<=end 且单调。"""
    sections.sort(key=lambda s: s.start_page)
    kept: list[ParsedSection] = []
    seen_pages: set[int] = set()
    for s in sections:
        if s.start_page in seen_pages:
            continue
        seen_pages.add(s.start_page)
        kept.append(s)
    for i, s in enumerate(kept):
        s.seq = i + 1
        nxt = kept[i + 1].start_page - 1 if i + 1 < len(kept) else page_count
        s.end_page = max(s.start_page, min(nxt, page_count))
    return kept


def _longest_increasing(items: list[tuple[int, int]]) -> set[int]:
    """items: [(index, number)]，返回最长严格递增子序列的下标集合。

    长度相同时偏向靠后的元素：真实章节在后文，目录残余在前文。
    """
    if not items:
        return set()
    dp = [1] * len(items)
    prev = [-1] * len(items)
    for i in range(len(items)):
        for j in range(i):
            if items[j][1] >= items[i][1]:
                continue
            cand = dp[j] + 1
            if cand > dp[i] or (cand == dp[i] and j > prev[i]):
                dp[i] = cand
                prev[i] = j
    best = max(range(len(items)), key=lambda k: (dp[k], k))
    chosen: set[int] = set()
    cur = best
    while cur != -1:
        chosen.add(items[cur][0])
        cur = prev[cur]
    return chosen


def _from_bookmarks(doc: pymupdf.Document, cfg: Settings) -> tuple[list[ParsedSection], list[str]]:
    toc = [(lvl, (title or "").strip(), int(pg)) for lvl, title, pg in doc.get_toc(simple=True)]
    toc = [(lvl, t, p) for lvl, t, p in toc if t and 1 <= p <= doc.page_count]
    if len(toc) < 3:
        return [], ["bookmark=none"]

    entries = [e for e in toc if e[0] <= 2]
    if len(entries) > 40:
        level1 = [e for e in entries if e[0] == 1]
        entries = level1 if len(level1) >= 3 else entries

    sections: list[ParsedSection] = []
    seen_pages: set[int] = set()
    for lvl, title, page in entries:
        if page in seen_pages and sections:
            continue
        seen_pages.add(page)
        sections.append(
            ParsedSection(
                seq=len(sections) + 1,
                level=lvl,
                title=_clean_title(title),
                start_page=page,
                end_page=doc.page_count,
                detect_by="bookmark",
            )
        )

    sections = _finalize(sections, doc.page_count)
    # 丢掉只占一页、后面紧跟更深层章节的"卷"容器（它们只是分隔页）。
    # 只认"第X部分/卷/篇/册/编"这种容器标题：单页的"第八章 投标文件格式"下接二级书签「封面」时
    # 是真实章节（它承载整章格式清单），不能按页数裁掉。
    pruned: list[ParsedSection] = []
    for i, s in enumerate(sections):
        nxt = sections[i + 1] if i + 1 < len(sections) else None
        is_container = (
            s.level == 1
            and s.end_page == s.start_page
            and nxt is not None
            and nxt.level > 1
            and _is_volume_heading(s.title)
        )
        if not is_container:
            pruned.append(s)
    return _finalize(pruned, doc.page_count), []


_VOLUME_HEADING = re.compile(r"^第\s*[一二三四五六七八九十百零〇\d]+\s*(?:部分|卷|篇|册|编)")


def _is_volume_heading(title: str) -> bool:
    compact = re.sub(r"\s+", "", title or "")
    return bool(_VOLUME_HEADING.match(compact)) or compact.endswith(("卷", "篇"))


def _from_regex(pages: list[str], toc_pages: set[int], cfg: Settings) -> tuple[list[ParsedSection], list[str]]:
    hits: list[tuple[int, int, str, int | None]] = []
    for idx, text in enumerate(pages):
        page_no = idx + 1
        if page_no in toc_pages:
            continue
        lines = [ln for ln in text.splitlines() if ln.strip()]
        page_hits: list[tuple[int, int, str, int | None]] = []
        for i, line in enumerate(lines):
            if len(line) > cfg.section_max_title_len:
                continue
            got = _match_heading(line)
            if not got:
                continue
            level, title, num = got
            if not title and i + 1 < len(lines):
                nxt = lines[i + 1]
                if len(nxt) <= cfg.section_max_title_len and not SENTENCE_END.search(nxt):
                    title = _clean_title(nxt)
            if not title or SENTENCE_END.search(title):
                continue
            page_hits.append((page_no, level, title, num))
        # 一页列出 3 个以上章名，基本都是目录/索引页
        if len(page_hits) >= 3:
            continue
        hits.extend(page_hits)

    # 章号必须递增：目录残余、正文引用会破坏单调性，用最长递增子序列筛掉
    numbered = [(i, h[3]) for i, h in enumerate(hits) if h[3] is not None]
    if len(numbered) >= 3:
        keep = _longest_increasing(numbered)
        hits = [h for i, h in enumerate(hits) if h[3] is None or i in keep]

    deduped: list[tuple[int, int, str]] = []
    for page_no, level, title, _ in hits:
        if deduped and deduped[-1][2] == title and page_no - deduped[-1][0] <= 1:
            continue
        deduped.append((page_no, level, title))

    if len(deduped) < cfg.min_sections_from_regex:
        return [], [f"regex_hits={len(deduped)}<{cfg.min_sections_from_regex}"]

    sections = [
        ParsedSection(seq=i + 1, level=lvl, title=t, start_page=p, end_page=len(pages), detect_by="regex")
        for i, (p, lvl, t) in enumerate(deduped)
    ]
    return _finalize(sections, len(pages)), []


def _from_font(doc: pymupdf.Document, toc_pages: set[int], cfg: Settings) -> tuple[list[ParsedSection], list[str]]:
    sizes: list[float] = []
    page_lines: dict[int, list[tuple[str, float]]] = {}
    for page in doc:
        lines: list[tuple[str, float]] = []
        d = page.get_text("dict")
        for block in d.get("blocks", []):
            for line in block.get("lines", []):
                text = _clean_title("".join(span.get("text", "") for span in line.get("spans", [])))
                if not text:
                    continue
                size = max((span.get("size", 0.0) for span in line.get("spans", [])), default=0.0)
                lines.append((text, size))
                sizes.append(size)
        page_lines[page.number + 1] = lines

    if not sizes:
        return [], ["font=empty"]
    threshold = median(sizes) + cfg.font_heading_delta

    hits: list[tuple[int, str]] = []
    for page_no, lines in page_lines.items():
        if page_no in toc_pages:
            continue
        for text, size in lines:
            if size < threshold:
                continue
            if not (4 <= len(text) <= cfg.section_max_title_len):
                continue
            if SENTENCE_END.search(text):
                continue
            hits.append((page_no, text))

    deduped: list[tuple[int, str]] = []
    for page_no, text in hits:
        if deduped and deduped[-1][1] == text:
            continue
        deduped.append((page_no, text))

    if len(deduped) < cfg.min_sections_from_regex:
        return [], [f"font_hits={len(deduped)}"]

    sections = [
        ParsedSection(seq=i + 1, level=1, title=t, start_page=p, end_page=doc.page_count, detect_by="font")
        for i, (p, t) in enumerate(deduped)
    ]
    return _finalize(sections, doc.page_count), []


def _by_page(doc: pymupdf.Document) -> list[ParsedSection]:
    return [
        ParsedSection(seq=i + 1, level=1, title=f"第{i + 1}页", start_page=i + 1, end_page=i + 1, detect_by="page")
        for i in range(doc.page_count)
    ]


def detect_sections(
    doc: pymupdf.Document, pages: list[str], toc_pages: list[int], cfg: Settings
) -> tuple[list[ParsedSection], list[str]]:
    warnings: list[str] = []
    toc_set = set(toc_pages)

    sections, warn = _from_bookmarks(doc, cfg)
    if len(sections) >= 3:
        return sections, warnings + warn
    warnings += warn

    sections, warn = _from_regex(pages, toc_set, cfg)
    if sections:
        return sections, warnings + warn
    warnings += warn

    sections, warn = _from_font(doc, toc_set, cfg)
    if sections:
        return sections, warnings + warn
    warnings += warn

    warnings.append(f"fallback=page_by_page sections={doc.page_count}")
    return _by_page(doc), warnings

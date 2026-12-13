"""文本清洗：去水印哈希、跨页重复的页眉页脚、页码行，统一空白。

清洗必须可复现：不依赖随机、不依赖模型，同样的输入永远同样的输出。
"""

from __future__ import annotations

import re
from collections import Counter

from app.config import Settings

HEX_HASH = re.compile(r"\b[0-9a-fA-F]{16,}\b")
GUID = re.compile(r"\b[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\b")
DOTS_WITH_PAGE = re.compile(r"(\.{3,}|·{4,}|…{2,})\s*\d+\s*$")
PAGE_NO = re.compile(r"^\s*(第\s*\d+\s*页(\s*共\s*\d+\s*页)?|[-—–]\s*\d+\s*[-—–]|\d{1,3})\s*$")
ZERO_WIDTH = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff]")
SPACES = re.compile(r"[ \t\u3000]+")


def normalize_line(line: str) -> str:
    line = ZERO_WIDTH.sub("", line)
    line = SPACES.sub(" ", line)
    return line.strip()


def is_toc_page(text: str, cfg: Settings) -> bool:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) < cfg.toc_min_lines:
        return False
    hits = sum(1 for ln in lines if DOTS_WITH_PAGE.search(ln))
    return hits / len(lines) >= cfg.toc_line_ratio


def repeated_lines(raw_texts: list[str], cfg: Settings) -> set[str]:
    """跨页反复出现的短行（页眉、页脚、示范文本标题），供正文和 blocks 一起剔除。"""
    pages_lines = [[normalize_line(ln) for ln in t.splitlines()] for t in raw_texts]
    pages_lines = [[ln for ln in lines if ln] for lines in pages_lines]
    total = max(len(pages_lines), 1)
    freq: Counter[str] = Counter()
    for lines in pages_lines:
        freq.update(set(lines))
    return {
        ln
        for ln, cnt in freq.items()
        if cnt >= max(cfg.repeated_min_pages, int(total * cfg.repeated_line_ratio))
        and len(ln) <= cfg.section_max_title_len
    }


def clean_pages(raw_texts: list[str], cfg: Settings) -> tuple[list[str], list[str], list[int]]:
    """返回（清洗后文本列表、警告、疑似目录页页码）。"""
    warnings: list[str] = []
    pages_lines = [[normalize_line(ln) for ln in t.splitlines()] for t in raw_texts]
    pages_lines = [[ln for ln in lines if ln] for lines in pages_lines]

    repeated = repeated_lines(raw_texts, cfg)

    hash_hits = 0
    cleaned: list[str] = []
    for lines in pages_lines:
        kept: list[str] = []
        for ln in lines:
            new = GUID.sub("", HEX_HASH.sub("", ln)).strip()
            if new != ln:
                hash_hits += 1
                if not new:
                    continue
                ln = new
            if ln in repeated:
                continue
            if PAGE_NO.match(ln) and (not kept or all(PAGE_NO.match(x) for x in kept[-1:])):
                continue
            kept.append(ln)
        # 页码常出现在页脚：若最后一行是纯数字且整页行数较多，去掉
        if len(kept) >= 3 and PAGE_NO.match(kept[-1]):
            kept.pop()
        cleaned.append("\n".join(kept))

    if repeated:
        warnings.append(f"removed_repeated_lines={len(repeated)}")
    if hash_hits:
        warnings.append(f"removed_hash_fragments={hash_hits}")

    toc_pages = [i + 1 for i, t in enumerate(cleaned) if is_toc_page(t, cfg)]
    if toc_pages:
        warnings.append(f"toc_pages={toc_pages[:10]}{'...' if len(toc_pages) > 10 else ''}")
    return cleaned, warnings, toc_pages

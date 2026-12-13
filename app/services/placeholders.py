"""待填清单：把正文与表格里的占位符挑出来，告诉用户还差哪些内容。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

DEFAULT_PATTERNS = (
    "【待填写】",
    "【待补充】",
    "待填写",
    "待补充",
    "TODO",
    "XXX",
    "xxx",
    "×××",
    "＿＿",
    "____",
    "{{",
    "}}",
    "（待定）",
    "****",
)


@dataclass
class Placeholder:
    section_id: int
    seq: int
    title: str
    pattern: str
    location: str
    snippet: str
    count: int = 1
    block_index: int | None = None
    row: int | None = None
    col: int | None = None
    version: int = 1


def _snippet(text: str, start: int, end: int) -> str:
    left = max(0, start - 18)
    right = min(len(text), end + 18)
    return ("…" if left else "") + text[left:right].replace("\n", " ") + ("…" if right < len(text) else "")


def _expand(text: str, start: int, end: int) -> tuple[int, int, str]:
    """占位符落在【…】里时，把整个括号连同提示语当成一个 token，避免只替换“待填写”三个字。"""
    left = text.rfind("【", 0, start)
    if left >= 0 and "】" not in text[left:start]:
        right = text.find("】", end)
        if right >= 0 and "【" not in text[end:right]:
            return left, right + 1, text[left : right + 1]
    return start, end, text[start:end]


def _matches(text: str, patterns: Iterable[str]) -> list[tuple[int, int, str]]:
    """找出所有命中，重叠时保留更靠前、更长的那一个（避免“【待填写】”再报一次“待填写”）。"""
    spans: list[tuple[int, int, str]] = []
    for pattern in patterns:
        if not pattern:
            continue
        start = 0
        while True:
            pos = text.find(pattern, start)
            if pos < 0:
                break
            spans.append(_expand(text, pos, pos + len(pattern)))
            start = pos + len(pattern)

    spans.sort(key=lambda s: (s[0], -(s[1] - s[0])))
    picked: list[tuple[int, int, str]] = []
    for span in spans:
        if any(not (span[1] <= a or span[0] >= b) for a, b, _ in picked):
            continue
        picked.append(span)
    return picked


def _grouped(text: str, patterns: Iterable[str]) -> list[tuple[int, int, str, int]]:
    """同一段里同一个占位符出现多次时合成一条，带上出现次数。"""
    grouped: dict[str, tuple[int, int, int]] = {}
    order: list[str] = []
    for start, end, pattern in _matches(text, patterns):
        if pattern not in grouped:
            grouped[pattern] = (start, end, 1)
            order.append(pattern)
        else:
            first = grouped[pattern]
            grouped[pattern] = (first[0], first[1], first[2] + 1)
    return [(grouped[p][0], grouped[p][1], p, grouped[p][2]) for p in order]


def find_placeholders(
    sections: Iterable, patterns: Iterable[str] = DEFAULT_PATTERNS, limit: int = 200
) -> list[Placeholder]:
    found: list[Placeholder] = []
    patterns = tuple(patterns)
    for section in sections:
        for index, block in enumerate(section.blocks or []):
            if block.get("type") == "table":
                for r, row in enumerate(block.get("rows") or []):
                    for c, cell in enumerate(row):
                        text = str(cell or "")
                        for start, end, pattern, count in _grouped(text, patterns):
                            found.append(
                                Placeholder(
                                    section_id=section.id,
                                    seq=section.seq,
                                    title=section.title,
                                    pattern=pattern,
                                    location=f"表格 第{r + 1}行 第{c + 1}列",
                                    snippet=_snippet(text, start, end),
                                    count=count,
                                    block_index=index,
                                    row=r,
                                    col=c,
                                    version=getattr(section, "version", 1),
                                )
                            )
            else:
                text = str(block.get("text") or "")
                for start, end, pattern, count in _grouped(text, patterns):
                    found.append(
                        Placeholder(
                            section_id=section.id,
                            seq=section.seq,
                            title=section.title,
                            pattern=pattern,
                            location=f"段落 {index + 1}",
                            snippet=_snippet(text, start, end),
                            count=count,
                            block_index=index,
                            version=getattr(section, "version", 1),
                        )
                    )
            if len(found) >= limit:
                return found[:limit]
    return found

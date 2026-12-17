"""待填清单：把正文与表格里的占位符挑出来，告诉用户还差哪些内容。

每个“空”独立成一条（`occurrence` 表示同一段里同 pattern 的第几处），
这样 `日期：____年__月__日` 或多处下划线可以逐个填写，不再一格全替换。
"""

from __future__ import annotations

import re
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

_BLANK_WORDS = ("____", "＿＿", "****")
_DATE_TEMPLATE = re.compile(r"[_＿]{2,}[ \t]*年[ \t]*[_＿]{2,}[ \t]*月[ \t]*[_＿]{2,}[ \t]*日")
_SIGN_HINTS = ("签字", "盖章", "公章", "签章")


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
    occurrence: int = 0
    kind: str = "text"  # text | sign | date
    context: str = ""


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


def _tokens(text: str, patterns: Iterable[str]) -> list[tuple[int, int, str, bool]]:
    """返回 (start, end, token, is_date)，同一位置重叠时保留更长、更靠前的那一个。"""
    spans: list[tuple[int, int, str, bool]] = []
    # 日期模板整体算一个槽位：____年__月__日
    for m in _DATE_TEMPLATE.finditer(text):
        spans.append((m.start(), m.end(), m.group(0), True))

    date_spans = [(a, b) for a, b, _, _ in spans]
    for pattern in patterns:
        if not pattern:
            continue
        start = 0
        while True:
            pos = text.find(pattern, start)
            if pos < 0:
                break
            a, b = pos, pos + len(pattern)
            if pattern in _BLANK_WORDS:
                # 连续下划线是一整个空位（如 "_________" 只算一处，不拆成两个 ____）
                ch = pattern[0]
                while a > 0 and text[a - 1] == ch:
                    a -= 1
                while b < len(text) and text[b] == ch:
                    b += 1
                token = text[a:b]
            else:
                a, b, token = _expand(text, pos, pos + len(pattern))
            start = max(b, pos + len(pattern))
            if any(not (b <= da or a >= db) for da, db in date_spans):
                continue
            spans.append((a, b, token, False))

    spans.sort(key=lambda s: (s[0], -(s[1] - s[0])))
    picked: list[tuple[int, int, str, bool]] = []
    for span in spans:
        if any(not (span[1] <= a or span[0] >= b) for a, b, _, _ in picked):
            continue
        picked.append(span)
    picked.sort(key=lambda s: s[0])
    return picked


def _classify(pattern: str, text: str, start: int, is_date: bool) -> str:
    if is_date:
        return "date"
    left = text[max(0, start - 12) : start]
    if pattern in _BLANK_WORDS and "日期" in left:
        return "date"
    if any(hint in left for hint in _SIGN_HINTS) or any(hint in pattern for hint in _SIGN_HINTS):
        return "sign"
    return "text"


def replace_occurrence(text: str, pattern: str, value: str, occurrence: int = 0) -> str:
    """只替换第 occurrence 处（0 起）pattern；找不到就报错，交给页面刷新清单。"""
    if occurrence < 0:
        raise RuntimeError("占位符序号无效，请刷新待填清单")
    index = -1
    for _ in range(occurrence + 1):
        index = text.find(pattern, index + 1)
        if index < 0:
            raise RuntimeError("这个占位符已不存在，请刷新待填清单")
    return text[:index] + value + text[index + len(pattern) :]


def _emit(
    text: str,
    patterns: tuple[str, ...],
    found: list[Placeholder],
    limit: int,
    **where,
) -> None:
    seen: dict[str, int] = {}
    for start, end, token, is_date in _tokens(text, patterns):
        occurrence = seen.get(token, 0)
        seen[token] = occurrence + 1
        snippet = _snippet(text, start, end)
        found.append(
            Placeholder(
                pattern=token,
                snippet=snippet,
                count=1,
                occurrence=occurrence,
                kind=_classify(token, text, start, is_date),
                context=text,
                **where,
            )
        )
        if len(found) >= limit:
            return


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
                        _emit(
                            str(cell or ""),
                            patterns,
                            found,
                            limit,
                            section_id=section.id,
                            seq=section.seq,
                            title=section.title,
                            location=f"表格 第{r + 1}行 第{c + 1}列",
                            block_index=index,
                            row=r,
                            col=c,
                            version=getattr(section, "version", 1),
                        )
                        if len(found) >= limit:
                            return found[:limit]
            else:
                _emit(
                    str(block.get("text") or ""),
                    patterns,
                    found,
                    limit,
                    section_id=section.id,
                    seq=section.seq,
                    title=section.title,
                    location=f"段落 {index + 1}",
                    block_index=index,
                    version=getattr(section, "version", 1),
                )
                if len(found) >= limit:
                    return found[:limit]
    return found
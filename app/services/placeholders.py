"""待填清单：把正文与表格里的占位符挑出来，告诉用户还差哪些内容。

每个“空”独立成一条（`occurrence` 表示同一段里同 pattern 的第几处，
`offset` 是该空在段落/单元格文本里的起始下标，用于稳定定位），
这样 `日期：____年__月__日`、多处下划线、空标签或括号示例值可以逐个填写。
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
# 没有下划线、只留了“年月日”的日期空位（常见于声明函落款）
_DATE_CN_TEMPLATE = re.compile(r"日期[：:]\s*年\s*月\s*日")
# 成对中文括号里是示例值，而不是真内容（如“参加（单位名称）的（项目名称）”）
_EXAMPLE_PAREN = re.compile(
    r"（(?:单位名称|公司名称|项目名称|采购项目名称|企业名称|标的名称|"
    r"采购文件中明确的所属行业|所属行业|中型企业、小型企业、微型企业|"
    r"产品名称\d*|厂名|生产厂名|厂址|生产厂址|规定比例|关键组件|关键工序)）"
)
# 表单标签行后面完全留空：“单位名称（盖章）：”“日期：”
_EMPTY_LABEL = re.compile(
    r"(?:公司（单位）名称|投标人(?:全称|名称)?|投标供应商(?:全称|名称)?|"
    r"供应商(?:全称|名称)?|单位名称|公司名称|企业名称|"
    r"法定代表人或(?:其)?(?:委托代理人|授权代表|授权委托人)|"
    r"法定代表人(?:（单位负责人）)?|委托代理人|授权委托人|受托人|授权代表|日期)"
    r"(?:[（(][^）)\n]{0,12}[）)])?[：:](?=\s*(?:\n|$))"
)
_SIGN_HINTS = ("签字", "签名", "盖章", "公章", "签章", "电子章", "印章")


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
    offset: int = 0
    kind: str = "text"  # text | sign | date
    context: str = ""


def _snippet(text: str, start: int, end: int) -> str:
    left = max(0, start - 24)
    right = min(len(text), end + 24)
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
    # 日期模板整体算一个槽位：____年__月__日 / 日期：年月日
    for regex in (_DATE_TEMPLATE, _DATE_CN_TEMPLATE):
        for m in regex.finditer(text):
            spans.append((m.start(), m.end(), m.group(0), True))

    # 中文括号示例值与空标签；和上面的日期模板重叠时由后面的过滤统一去重。
    # 下划线后紧跟示例标签（如“________（项目名称）”）是一个整体空位：
    # 只替下划线会留下“（项目名称）”，下一轮回填又会把标签当新空位填一遍。
    for m in _EXAMPLE_PAREN.finditer(text):
        left = m.start() - 1
        while left >= 0 and text[left] in " \t":
            left -= 1
        if left >= 0 and text[left] in "_＿":
            start = left
            while start > 0 and text[start - 1] in "_＿":
                start -= 1
            spans.append((start, m.end(), text[start : m.end()], False))
            continue
        before = text[max(0, m.start() - 1) : m.start()]
        if before == "【":
            continue
        spans.append((m.start(), m.end(), m.group(0), False))

    for m in _EMPTY_LABEL.finditer(text):
        spans.append((m.start(), m.end(), m.group(0), m.group(0).startswith("日期")))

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


def _apply_pattern_affixes(pattern: str, value: str) -> str:
    """空标签（“单位名称（盖章）：”）和“日期：年月日”这类槽位要保留标签前缀。"""
    value = value.strip()
    if pattern.startswith(("日期：", "日期:")):
        if value.startswith(("日期：", "日期:")):
            return value
        return pattern[:1] + pattern[1:3].replace(":", "：") + value
    if pattern.endswith(("：", ":")) and len(pattern) <= 24 and "：" not in value[:1] and ":" not in value[:1]:
        return pattern + value
    return value


def replace_occurrence(
    text: str, pattern: str, value: str, occurrence: int = 0, offset: int | None = None
) -> str:
    """只替换指定的那一处 pattern；有 offset 时优先按 offset 定位。

    找不到或 offset 已失效就报错，交给页面刷新清单。
    """
    if occurrence < 0:
        raise RuntimeError("占位符序号无效，请刷新待填清单")
    if offset is not None:
        if offset < 0 or offset + len(pattern) > len(text) or text[offset : offset + len(pattern)] != pattern:
            raise RuntimeError("这个占位符的位置已变化，请刷新待填清单")
        index = offset
    else:
        index = -1
        for _ in range(occurrence + 1):
            index = text.find(pattern, index + 1)
            if index < 0:
                raise RuntimeError("这个占位符已不存在，请刷新待填清单")
    replacement = _apply_pattern_affixes(pattern, value)
    return text[:index] + replacement + text[index + len(pattern) :]


def count_tokens(text: str, patterns: Iterable[str] = DEFAULT_PATTERNS) -> int:
    """统计一段文本里识别出的空位数量（导出附录与待填清单共用同一套识别）。"""
    return len(find_tokens(text, patterns))


def find_tokens(
    text: str, patterns: Iterable[str] = DEFAULT_PATTERNS
) -> list[tuple[int, int, str, bool]]:
    """公开的空位扫描结果：(start, end, token, is_date)，供 R24 等规则复用。"""
    return _tokens(text or "", tuple(patterns))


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
                offset=start,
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
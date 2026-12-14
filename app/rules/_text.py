"""规则共用的文本与金额小工具。纯函数，无副作用。"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

_UNIT = {"亿": Decimal(10) ** 8, "亿元": Decimal(10) ** 8, "万": Decimal(10) ** 4, "万元": Decimal(10) ** 4}

_MONEY_RE = re.compile(r"(\d[\d,，]*(?:\.\d+)?)\s*(亿元|万元|亿|万)?")
_SERIAL_RE = re.compile(r"^(第[一二三四五六七八九十百]+[章部分节]|[一二三四五六七八九十]+[、.．]|[（(][一二三四五六七八九十\d]+[）)]|\d+[、.．)）])")


def parse_money(text: str | None) -> Decimal | None:
    """把“333.370929万元”“1,200,000.00 元”解析成 Decimal（单位：元）。"""
    if not text:
        return None
    cleaned = text.replace(" ", "").replace("　", "")
    m = _MONEY_RE.search(cleaned)
    if not m:
        return None
    try:
        num = Decimal(m.group(1).replace(",", "").replace("，", ""))
    except InvalidOperation:
        return None
    return num * _UNIT.get(m.group(2) or "元", Decimal(1))


def normalize_title(title: str) -> str:
    """去掉序号、空白、标点，用于章节名比对。"""
    t = title.strip()
    t = _SERIAL_RE.sub("", t)
    t = re.sub(r"[\s　:：、，,。.·\-—_（）()\[\]【】]", "", t)
    return t


def snippet(text: str, start: int, end: int, width: int = 24) -> str:
    a = max(0, start - width)
    b = min(len(text), end + width)
    return text[a:b].replace("\n", " ").strip()


def chapter_lister(titles: list[str], limit: int = 4) -> str:
    """命中多个章节时的短句：前 limit 个用「」括起、顿号连接，超出折成“等 N 章”。"""
    head = "、".join(f"「{t}」" for t in titles[:limit])
    return head + (f" 等 {len(titles)} 章" if len(titles) > limit else "")


def iter_sentences(body: str) -> list[tuple[int, int, str]]:
    """粗粒度切句，正则扫描时给证据用。"""
    out: list[tuple[int, int, str]] = []
    for m in re.finditer(r"[^。！？\n]{4,}[。！？]?", body):
        out.append((m.start(), m.end(), m.group(0)))
    return out


def labeled_values(text: str, labels: list[str] | tuple[str, ...], max_len: int = 80) -> list[str]:
    """抓“项目名称：XXX”“投标人名称：XXX”这类字段值，按行截断。"""
    if not labels:
        return []
    pattern = rf"(?:{'|'.join(re.escape(x) for x in labels)})\s*[:：]\s*([^\n，,。；;]{{1,{max_len}}})"
    return [m.group(1).strip() for m in re.finditer(pattern, text)]


def squash(text: str) -> str:
    """去掉空白与常见标点，用于“同一个名称”的宽松比较。"""
    return re.sub(r"[\s　:：、，,。.；;·\-—_（）()\[\]【】“”\"']", "", text or "")


def same_name(a: str, b: str) -> bool:
    x, y = squash(a), squash(b)
    if not x or not y:
        return False
    return x in y or y in x


_CN_DIGITS = {
    "零": 0,
    "〇": 0,
    "一": 1,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
    "壹": 1,
    "贰": 2,
    "叁": 3,
    "肆": 4,
    "伍": 5,
    "陆": 6,
    "柒": 7,
    "捌": 8,
    "玖": 9,
}
_CN_UNITS = {"十": 10, "拾": 10, "百": 100, "佰": 100, "千": 1000, "仟": 1000}


def cn_number(text: str) -> int | None:
    """把“壹拾贰万叁仟”解析成整数；只处理金额里常见的中文数字。"""
    if not text:
        return None
    total = 0
    section = 0
    number = 0
    for ch in text:
        if ch in _CN_DIGITS:
            number = _CN_DIGITS[ch]
        elif ch in _CN_UNITS:
            section += (number or 1) * _CN_UNITS[ch]
            number = 0
        elif ch == "万":
            total += (section + number) * 10000
            section = number = 0
        elif ch == "亿":
            total = (total + section + number) * 100000000
            section = number = 0
    return total + section + number


def cn_amount_to_yuan(text: str) -> Decimal | None:
    """“壹拾万元整” → Decimal(100000)；整数元，角分按小数接。"""
    if not text:
        return None
    main, _, frac = text.partition("元")
    if not main:
        main, _, frac = text.partition("圆")
    integer = cn_number(main)
    if integer is None:
        return None
    value = Decimal(integer)
    jiao = re.search(r"([零壹贰叁肆伍陆柒捌玖])角", frac)
    fen = re.search(r"([零壹贰叁肆伍陆柒捌玖])分", frac)
    if jiao:
        value += Decimal(_CN_DIGITS[jiao.group(1)]) / 10
    if fen:
        value += Decimal(_CN_DIGITS[fen.group(1)]) / 100
    return value


def title_number(title: str) -> int | None:
    """标题里的一级序号：“第三章”→3，“三、”→3；没有则 None。"""
    m = re.match(r"^\s*第\s*([一二三四五六七八九十百零\d]+)\s*[章节部分]", title)
    if not m:
        m = re.match(r"^\s*([一二三四五六七八九十]+)\s*[、.．]", title)
    if not m:
        return None
    token = m.group(1)
    if token.isdigit():
        return int(token)
    return cn_number(token)

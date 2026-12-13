"""抽取结果校验：页码必须存在，source_quote 必须能在该页原文里找到。

校验不过就降级为 unverifiable，绝不猜、绝不润色。
"""

from __future__ import annotations

import re

SPACES = re.compile(r"\s+")


def norm(text: str) -> str:
    return SPACES.sub("", text or "")


def quote_in_page(quote: str | None, page_text: str | None, min_len: int = 6) -> bool:
    if not quote or not page_text:
        return False
    q = norm(quote)
    if len(q) < min_len:
        return False
    return q in norm(page_text)


def page_ok(page: int | None, page_count: int) -> bool:
    return page is not None and 1 <= page <= page_count

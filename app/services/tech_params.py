"""从招标文件采购需求自动提取技术参数并生成对照表。

流程：定位采购需求/技术规格章节 → 按页窗口送给模型拆成逐条参数 →
生成「参数项 / 招标要求 / 投标响应 / 偏离结论」行 → 写入项目 tech_params，
并把对照表插入标书的「技术指标偏离表 / 采购需求偏离表」等章节。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable

from app.config import Settings
from app.generation.blocks import blocks_to_text, split_paragraphs
from app.llm.client import LLMClient, LLMTruncated, LLMUnavailable
from app.rules._text import squash

PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "tech_params.md"
MAX_TECH_PARAMS = 150

SECTION_KEYWORDS = (
    "采购需求",
    "采购内容",
    "项目说明和采购需求",
    "技术标准和要求",
    "技术规格",
    "技术参数",
    "货物需求",
    "服务要求",
    "采购标",
)
SECTION_EXCLUDE = (
    "投标文件格式",
    "评标",
    "评审",
    "评分",
    "资格",
    "合同条款及格式",
    "合同格式",
    "合同（样本）",
    "拟签订的合同文本",
    "中标",
)
TABLE_HEADER = ["序号", "参数项", "招标要求", "投标响应", "偏离结论"]

_NORMALIZE_DEVIATION = {
    "none": "none",
    "无偏离": "none",
    "满足": "none",
    "positive": "positive",
    "正偏离": "positive",
    "negative": "negative",
    "负偏离": "negative",
    "unknown": "unknown",
    "待核": "unknown",
}
_DEVIATION_LABEL = {
    "none": "无偏离",
    "positive": "正偏离",
    "negative": "负偏离",
    "unknown": "待核",
}
_SIGNATURE_HINTS = ("投标人（盖章", "供应商（盖章", "法定代表人", "授权代表", "日期：")
_GENERIC_REQUIREMENT = re.compile(
    r"^(?:按(?:招标文件|投标|采购人|采购需求|合同)?(?:要求|承诺)执行|"
    r"完全响应(?:招标文件|采购需求)?|满足(?:招标文件|采购需求)?要求|符合(?:招标文件|采购需求)?要求)$"
)
_STRONG_TITLE_TERMS = (
    "偏离表",
    "偏差表",
    "响应与偏差",
    "技术参数",
    "技术指标",
    "技术规格",
    "参数响应",
    "参数偏离",
    "采购需求",
    "需求偏离",
    "要求响应",
)


def _norm_title(title: str) -> str:
    return squash(title or "")


def pick_procurement_pages(parsed: dict[str, Any]) -> list[int]:
    """定位采购需求/技术规格章节页，重复印刷的同一章节只取首次出现。"""
    pages = {
        int(p.get("page_no") or i + 1): p
        for i, p in enumerate(parsed.get("pages") or [])
        if isinstance(p, dict)
    }
    toc_pages = set(int(x) for x in (parsed.get("toc_pages") or []))
    chosen: list[int] = []
    seen_titles: set[str] = set()
    seen_pages: set[int] = set()
    for sec in parsed.get("sections") or []:
        if not isinstance(sec, dict):
            continue
        title = str(sec.get("title") or "").strip()
        if not title or not any(k in title for k in SECTION_KEYWORDS):
            continue
        if any(k in title for k in SECTION_EXCLUDE):
            continue
        key = _norm_title(title)
        if key in seen_titles:
            continue
        seen_titles.add(key)
        start = int(sec.get("start_page") or 0)
        end = int(sec.get("end_page") or start)
        for page_no in range(start, end + 1):
            if page_no in toc_pages or page_no in seen_pages:
                continue
            page = pages.get(page_no)
            text = str((page or {}).get("text") or "").strip()
            if not text or "......" in text:
                continue
            seen_pages.add(page_no)
            chosen.append(page_no)
            if len(chosen) >= 24:
                return chosen
    return chosen


def _windows(pages: list[int], texts: dict[int, str], max_chars: int = 3400) -> list[list[int]]:
    if not pages:
        return []
    limit = max(int(max_chars), 1200)
    windows: list[list[int]] = []
    buf: list[int] = []
    size = 0
    for page_no in pages:
        n = len(texts.get(page_no, ""))
        if buf and size + n > limit:
            windows.append(buf)
            buf, size = [], 0
        buf.append(page_no)
        size += n
    if buf:
        windows.append(buf)
    return windows


def _render(pages: list[int], texts: dict[int, str]) -> str:
    return "\n\n".join(f"【第{p}页】\n{texts.get(p, '')}" for p in pages)


def _clip(text: Any, limit: int) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    return s if len(s) <= limit else s[: limit - 1] + "…"


def _norm_deviation(raw: Any) -> str:
    return _NORMALIZE_DEVIATION.get(str(raw or "").strip().lower(), "none")


def _is_generic_requirement(required: str) -> bool:
    """过滤“按投标承诺执行 / 完全响应”这类没有信息量的兜底句，不占对照表行。"""
    return bool(_GENERIC_REQUIREMENT.fullmatch(squash(required)))


def _profile_brief(profile: dict[str, Any] | None) -> str:
    if not profile:
        return "- （未绑定投标人资料）"
    lines: list[str] = []
    for key, label in (("company_name", "单位名称"), ("industry", "行业")):
        value = str(profile.get(key) or "").strip()
        if value:
            lines.append(f"- {label}：{value}")
    products = profile.get("products") or []
    if isinstance(products, list):
        names = [
            str(p.get("name") or "").strip()
            for p in products
            if isinstance(p, dict) and str(p.get("name") or "").strip()
        ]
        if names:
            lines.append("- 主要产品：" + "、".join(names[:10]))
    return "\n".join(lines) or "- （投标人资料未填写行业/产品）"


def _absorb_rows(
    data: dict[str, Any], page_label: int | None, page_count: int, out: list[dict[str, Any]], seen: set[str]
) -> None:
    for raw in data.get("items") or []:
        if not isinstance(raw, dict):
            continue
        item = _clip(raw.get("item"), 80)
        required = _clip(raw.get("required"), 320)
        if not item or not required or _is_generic_requirement(required):
            continue
        key = squash(item + required)
        if key in seen:
            continue
        seen.add(key)
        offered = _clip(raw.get("offered"), 320) or f"满足：{required}"
        try:
            page = int(raw.get("page")) if raw.get("page") is not None else page_label
        except (TypeError, ValueError):
            page = page_label
        if page is not None and not (1 <= page <= page_count):
            page = None
        out.append(
            {
                "item": item,
                "required": required,
                "offered": offered,
                "deviation": _norm_deviation(raw.get("deviation")),
                "page": page,
            }
        )


def extract_tech_params(
    parsed: dict[str, Any],
    llm: LLMClient,
    cfg: Settings,
    *,
    profile: dict[str, Any] | None = None,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """从采购需求章节提取技术参数并起草默认响应，返回 {items, pages, warnings}。"""
    pages = pick_procurement_pages(parsed)
    if not pages:
        return {
            "items": [],
            "pages": [],
            "warnings": ["未找到采购需求/技术规格章节，无法自动提取技术参数；请在检查页手工录入。"],
        }

    all_pages = {
        int(p.get("page_no") or i + 1): str(p.get("text") or "")
        for i, p in enumerate(parsed.get("pages") or [])
        if isinstance(p, dict)
    }
    page_count = int(parsed.get("page_count") or len(all_pages))
    system = PROMPT_PATH.read_text(encoding="utf-8")
    profile_text = _profile_brief(profile)
    max_tokens = max(int(getattr(cfg, "extract_max_tokens", 4096) or 4096), 8192)
    items: list[dict[str, Any]] = []
    warnings: list[str] = []
    seen: set[str] = set()
    errors: list[str] = []
    max_items = MAX_TECH_PARAMS

    def call_window(win: list[int]) -> None:
        if len(items) >= max_items:
            return
        user = f"【投标人概况】\n{profile_text}\n\n【采购需求】\n{_render(win, all_pages)}"
        try:
            data = llm.call_json(system, user, max_tokens=max_tokens)
        except LLMTruncated:
            if len(win) <= 1:
                warnings.append(f"第 {win[0]} 页技术参数输出被截断，已跳过")
                return
            mid = len(win) // 2
            call_window(win[:mid])
            call_window(win[mid:])
            return
        _absorb_rows(data, win[0], page_count, items, seen)

    for win in _windows(pages, all_pages, getattr(cfg, "extract_window_chars", 3400)):
        if progress:
            progress(f"技术参数：第 {win[0]}–{win[-1]} 页")
        try:
            call_window(win)
        except LLMUnavailable as exc:
            errors.append(str(exc))
            break
        if len(items) >= max_items:
            warnings.append(f"技术参数超过 {max_items} 条，已保留前 {max_items} 条")
            break

    if not items and errors:
        raise RuntimeError(f"自动提取技术参数失败：{errors[0]}")
    if not items:
        warnings.append("未在采购需求章节提取到逐项技术参数（可能详见附件、图纸或另册），请手工录入。")
    return {"items": items[:max_items], "pages": pages, "warnings": warnings}


def _title_score(title: str) -> int:
    score = 0
    if "偏离表" in title or "偏差表" in title:
        score += 3
    if any(k in title for k in ("技术参数", "技术指标", "技术规格", "参数响应", "参数偏离")):
        score += 3
    if "采购需求" in title or "需求偏离" in title or "要求响应" in title or "响应与偏差" in title:
        score += 2
    if "技术" in title or "参数" in title:
        score += 1
    return score


def find_tech_section(sections: list[dict[str, Any]]) -> dict[str, Any] | None:
    candidates: list[tuple[int, int, dict[str, Any]]] = []
    for index, sec in enumerate(sections):
        if not isinstance(sec, dict):
            continue
        title = str(sec.get("title") or "").strip()
        if not title or "封面" in title or "目录" in title:
            continue
        score = _title_score(title)
        if score == 0:
            continue
        if not (any(k in title for k in _STRONG_TITLE_TERMS) or "技术" in title or "参数" in title):
            continue
        candidates.append((score, -index, sec))
    if not candidates:
        return None
    return max(candidates, key=lambda item: (item[0], item[1]))[2]


def comparison_table_rows(rows: list[dict[str, Any]]) -> list[list[str]]:
    table = [list(TABLE_HEADER)]
    for i, row in enumerate(rows, start=1):
        deviation = _norm_deviation(row.get("deviation"))
        table.append(
            [
                str(i),
                str(row.get("item") or ""),
                str(row.get("required") or ""),
                str(row.get("offered") or ""),
                _DEVIATION_LABEL.get(deviation, "待核"),
            ]
        )
    return table


def _is_tech_table(block: dict[str, Any]) -> bool:
    if block.get("type") != "table":
        return False
    rows = block.get("rows") or []
    if not rows or not isinstance(rows[0], list):
        return False
    header = "".join(str(c) for c in rows[0])
    return "参数项" in header and ("招标要求" in header or "偏离结论" in header)


def apply_tech_rows_to_sections(gen: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    """把对照表插入标书的技术参数/偏离表章节，保留落款等原有文本块。"""
    if not rows:
        return {"seq": None, "title": "", "replaced": False}
    sections = gen.get("sections") or []
    target = find_tech_section(sections)
    if target is None:
        return {"seq": None, "title": "", "replaced": False}

    old_blocks = target.get("blocks") or split_paragraphs(str(target.get("body") or ""))
    kept = [dict(b) for b in old_blocks if isinstance(b, dict) and not _is_tech_table(b)]
    pos = len(kept)
    for i, block in enumerate(kept):
        if block.get("type") == "text" and any(
            hint in str(block.get("text") or "") for hint in _SIGNATURE_HINTS
        ):
            pos = i
            break
    table = {"type": "table", "rows": comparison_table_rows(rows)}
    new_blocks = kept[:pos] + [table] + kept[pos:]
    body = blocks_to_text(new_blocks)
    target["blocks"] = new_blocks
    target["body"] = body
    target["word_count"] = len(body)
    return {"seq": int(target.get("seq") or 0), "title": str(target.get("title") or ""), "replaced": True}
"""抽取编排：路由 → 分窗 → 逐模块调模型 → 校验 → 合并。"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date
from pathlib import Path

from app.config import Settings
from app.extraction.dto import (
    FACT_KEYS,
    SCORE_KINDS,
    FactItem,
    FactSet,
    FormatItem,
    RejectItemDTO,
    ScoreItemDTO,
)
from app.extraction.router import route
from app.extraction.validate import page_ok, quote_in_page
from app.llm.client import LLMClient, LLMTruncated, LLMUnavailable
from app.parsing.dto import ParsedTender

PROMPT_DIR = Path(__file__).resolve().parent / "prompts"
MODULES = ("basic", "qualification", "scoring", "submission", "reject", "format")

Progress = Callable[[str], None]


def _load_prompt(name: str) -> str:
    return (PROMPT_DIR / f"{name}.md").read_text(encoding="utf-8")


def _windows(pages: list[int], texts: dict[int, str], max_chars: int) -> list[list[int]]:
    windows: list[list[int]] = []
    buf: list[int] = []
    size = 0
    for p in pages:
        n = len(texts.get(p, ""))
        if buf and size + n > max_chars:
            windows.append(buf)
            buf, size = [], 0
        buf.append(p)
        size += n
    if buf:
        windows.append(buf)
    return windows


def _render(pages: list[int], texts: dict[int, str]) -> str:
    return "\n\n".join(f"【第{p}页】\n{texts.get(p, '')}" for p in pages)


def extract_all(
    parsed: ParsedTender,
    llm: LLMClient,
    cfg: Settings,
    modules: tuple[str, ...] | None = None,
    progress: Progress | None = None,
) -> FactSet:
    texts = {p.page_no: p.text for p in parsed.pages}
    routes = route(parsed)
    result = FactSet()

    for name in modules or MODULES:
        pages = routes.get(name, [])
        if not pages:
            result.warnings.append(f"{name}: 无匹配页面")
            continue
        system = _load_prompt(name)
        got = 0
        for win in _windows(pages, texts, cfg.extract_window_chars):
            if progress:
                progress(f"{name}: 第 {win[0]}–{win[-1]} 页")
            try:
                got += _call_window(name, llm, system, win, texts, parsed.page_count, result)
            except LLMUnavailable as exc:
                result.warnings.append(f"{name}: {exc}")
                break
        if got == 0:
            result.warnings.append(f"{name}: 本次未抽到条目")

    _merge(result)
    _repair_deadline(result, texts)
    _repair_project_code(result, texts)
    return result


def _call_window(
    name: str,
    llm: LLMClient,
    system: str,
    win: list[int],
    texts: dict[int, str],
    page_count: int,
    out: FactSet,
) -> int:
    """输出被截断时把窗口二分重试；单页仍截断则记警告跳过。"""
    try:
        data = llm.call_json(
            system,
            _render(win, texts),
            max_tokens=getattr(getattr(llm, "cfg", None), "extract_max_tokens", None),
        )
    except LLMTruncated:
        if len(win) <= 1:
            out.warnings.append(f"{name}: 第 {win[0]} 页输出仍被截断，已跳过")
            return 0
        mid = len(win) // 2
        return _call_window(name, llm, system, win[:mid], texts, page_count, out) + _call_window(
            name, llm, system, win[mid:], texts, page_count, out
        )
    return _absorb(data, texts, page_count, out)


def _absorb(data: dict, texts: dict[int, str], page_count: int, out: FactSet) -> int:
    added = 0

    for raw in data.get("facts") or []:
        key = str(raw.get("fact_key") or "").strip()
        value = str(raw.get("value") or "").strip()
        if key not in FACT_KEYS or not value:
            continue
        page = _int(raw.get("page"))
        quote = raw.get("source_quote")
        ok = page_ok(page, page_count) and quote_in_page(quote, texts.get(page or 0))
        if _is_placeholder(value):
            ok = False  # "见前附表""未明确"不是可用值，降级但保留
        out.facts.append(
            FactItem(
                fact_key=key,  # type: ignore[arg-type]
                value=value,
                unit=(raw.get("unit") or None),
                page=page,
                source_quote=quote,
                state="ok" if ok else "unverifiable",
            )
        )
        added += 1

    for raw in data.get("scores") or []:
        factor = str(raw.get("factor") or "").strip()
        if not factor:
            continue
        page = _int(raw.get("page"))
        quote = raw.get("source_quote")
        if not (page_ok(page, page_count) and quote_in_page(quote, texts.get(page or 0))):
            continue  # 评分项必须有据可查，对不上直接丢弃
        # 模型没给 kind 或给了别的值（老 prompt / 抽风）时按 "score" 兜底：
        # R03 还会用“有没有分值”做第二道判断，不会因此把否决条款判成缺章节。
        kind = raw.get("kind") if raw.get("kind") in SCORE_KINDS else "score"
        out.scores.append(
            ScoreItemDTO(
                kind=kind,  # type: ignore[arg-type]
                factor=factor,
                standard=str(raw.get("standard") or ""),
                max_score=_float(raw.get("max_score")),
                page=page,
                source_quote=quote,
            )
        )
        added += 1

    for raw in data.get("rejects") or []:
        clause = str(raw.get("clause") or "").strip()
        if not clause:
            continue
        page = _int(raw.get("page"))
        quote = raw.get("source_quote")
        if not (page_ok(page, page_count) and quote_in_page(quote, texts.get(page or 0))):
            continue
        stage = "opening" if raw.get("stage") == "opening" else "evaluation"
        kind = "compliance" if raw.get("kind") == "compliance" else "reject"
        out.rejects.append(
            RejectItemDTO(clause=clause, kind=kind, stage=stage, page=page, source_quote=quote)
        )
        added += 1

    for raw in data.get("formats") or []:
        title = str(raw.get("title") or "").strip()
        if not title:
            continue
        page = _int(raw.get("page"))
        out.formats.append(
            FormatItem(
                title=title,
                requirement=str(raw.get("requirement") or ""),
                page=page if page_ok(page, page_count) else None,
            )
        )
        added += 1

    return added


def _normalize_price_cap_unit(facts: list[FactItem]) -> None:
    """招标公告偶发单位笔误：投资额写“333.370929 万元”，合同估算价写“333.370929 元”。

    数值完全相同、单位一个是万元一个是元时，把限价的单位跟随预算/投资额，
    避免开标一览表等导出内容显示成“333.370929 元”。
    """
    by_key = {f.fact_key: f for f in facts}
    budget = by_key.get("budget")
    cap = by_key.get("price_cap")
    if budget is None or cap is None:
        return
    budget_unit = (budget.unit or "").strip()
    cap_unit = (cap.unit or "").strip()
    if "万" in budget_unit and cap_unit == "元" and budget.value.strip() == cap.value.strip():
        cap.unit = budget_unit


def _merge(result: FactSet) -> None:
    best: dict[str, FactItem] = {}
    for f in result.facts:
        cur = best.get(f.fact_key)
        if cur is None or _fact_rank(f) > _fact_rank(cur):
            best[f.fact_key] = f
    result.facts = [best[k] for k in FACT_KEYS if k in best]
    _normalize_price_cap_unit(result.facts)

    seen: set[tuple[str, int | None]] = set()
    merged_scores: list[ScoreItemDTO] = []
    for s in result.scores:
        key = (s.factor, s.page)
        if key in seen:
            continue
        seen.add(key)
        s.seq = len(merged_scores) + 1
        merged_scores.append(s)
    result.scores = merged_scores

    seen_clauses: set[str] = set()
    merged_rejects: list[RejectItemDTO] = []
    for r in result.rejects:
        key = "".join(r.clause.split())[:24]
        if key in seen_clauses:
            continue
        seen_clauses.add(key)
        merged_rejects.append(r)
    result.rejects = merged_rejects

    seen_titles: set[str] = set()
    merged_formats: list[FormatItem] = []
    for f in result.formats:
        key = "".join(f.title.split())
        if key in seen_titles:
            continue
        seen_titles.add(key)
        merged_formats.append(f)
    result.formats = merged_formats


PLACEHOLDER_HINTS = ("见投标人须知", "未在本页明确", "详见", "未明确", "另行通知")


def _is_placeholder(value: str) -> bool:
    return any(h in value for h in PLACEHOLDER_HINTS)


def _fact_rank(f: FactItem) -> tuple[int, int, int]:
    # 投标截止时间优先选带具体日期的取值，避免“投标截止时间止，投标人少于3个的”
    # 这种条件句因为更长而压过真正的日期。
    date_rank = 1 if (f.fact_key == "deadline" and _has_deadline_date(f.value)) else 0
    return (1 if f.state == "ok" else 0, date_rank, len(f.value))


_DEADLINE_LABELS = (
    "投标文件递交截止时间",
    "递交投标文件的截止时间",
    "投标截止时间",
    "递交截止时间",
    "投标截止日期",
)
_DEADLINE_DATE_RE = re.compile(
    r"(?P<year>\d{4})\s*[年\-/.]\s*(?P<month>\d{1,2})\s*[月\-/.]\s*(?P<day>\d{1,2})\s*日?"
    r"(?:[^\n]{0,12}?(?P<ampm>上午|下午|中午|晚上)?\s*(?P<hour>\d{1,2})\s*[:：时点]\s*"
    r"(?P<minute>\d{1,2})?(?:\s*[:：]\s*(?P<second>\d{1,2}))?\s*分?)?"
)
_DEADLINE_TAILS = ("止", "前", "不足", "少于", "重新招标", "不予受理")


def _valid_deadline_match(match: re.Match[str]) -> bool:
    year, month, day = int(match.group("year")), int(match.group("month")), int(match.group("day"))
    try:
        date(year, month, day)
    except ValueError:
        return False
    hour = match.group("hour")
    minute = match.group("minute")
    if hour is not None and not 0 <= int(hour) <= 23:
        return False
    if minute is not None and not 0 <= int(minute) <= 59:
        return False
    return True


def _has_deadline_date(value: str | None) -> bool:
    m = _DEADLINE_DATE_RE.search(value or "")
    return bool(m and _valid_deadline_match(m))


def _scan_deadline(texts: dict[int, str]) -> FactItem | None:
    """从原文里确定性地找“投标截止时间 + 具体日期”，兜底纠正模型抽错。"""
    for page_no in sorted(texts):
        text = texts.get(page_no) or ""
        for label in _DEADLINE_LABELS:
            start = 0
            while True:
                idx = text.find(label, start)
                if idx < 0:
                    break
                window = text[idx : idx + 140]
                line_end = window.find("\n")
                same_line = window[: line_end if line_end != -1 else len(window)]
                m = _DEADLINE_DATE_RE.search(same_line)
                if m is None and line_end != -1:
                    # 表格/前附表里标签与日期偶尔换行，再看下一行，但排除条件句。
                    next_line = window[line_end + 1 :].split("\n", 1)[0]
                    if not any(tok in next_line[:12] for tok in _DEADLINE_TAILS):
                        m = _DEADLINE_DATE_RE.search(next_line)
                        if m is not None:
                            window = window[: line_end + 1] + next_line[: m.end()]
                if m is not None and _valid_deadline_match(m):
                    between = window[len(label) : m.start()]
                    if not any(tok in between for tok in _DEADLINE_TAILS):
                        value = " ".join(m.group(0).split())
                        quote = window.strip()
                        return FactItem(
                            fact_key="deadline",
                            value=value,
                            page=page_no,
                            source_quote=quote,
                            state="ok",
                        )
                start = idx + len(label)
    return None


def _repair_deadline(result: FactSet, texts: dict[int, str]) -> None:
    existing = next((f for f in result.facts if f.fact_key == "deadline"), None)
    found = _scan_deadline(texts)
    if found is not None:
        if existing is None or not _has_deadline_date(existing.value):
            result.facts = [f for f in result.facts if f.fact_key != "deadline"] + [found]
        return
    if existing is not None and not _has_deadline_date(existing.value):
        suspicious = any(tok in existing.value for tok in ("投标人少于", "重新招标", "不足 3", "不足3"))
        if suspicious or len(existing.value) > 60:
            # 条件句不是截止时间；宁可不展示，也不是把一整句废标条件当成日期。
            result.facts = [f for f in result.facts if f.fact_key != "deadline"]


_PROJECT_CODE_RE = re.compile(
    r"(?:招标项目编号|项目编号|招标编号|采购项目编号|采购计划编号|计划编号|采购编号|项目代码)"
    r"\s*[：:]\s*([^\n，,；;。]{2,40})"
)
# 字段名后面紧跟的下一行可能是别的条目（“3.项目编号：\n4.采购方式：公开招标”），
# 模型偶尔会把“采购方式：公开招标”这类相邻行错当成项目编号。
_CODE_REJECT_TOKENS = ("采购方式", "公开招标", "邀请招标", "竞争性磋商", "项目名称", "预算金额", "招标人", "采购人")


def _valid_project_code(value: str) -> bool:
    v = (value or "").strip()
    if len(v) < 2 or len(v) > 40 or _is_placeholder(v):
        return False
    if any(tok in v for tok in _CODE_REJECT_TOKENS):
        return False
    if re.match(r"^\d+\s*[.．、]", v):
        return False
    if "：" in v or ":" in v:
        return False
    if re.fullmatch(r"[\s年月日/．.\-—_]+", v) or ("年" in v and "月" in v and "日" in v):
        return False
    if v.startswith(("见", "详见", "无", "／", "/")):
        return False
    return True


def _scan_project_code(texts: dict[int, str]) -> FactItem | None:
    """模型只在编号是纯数字/字母时才填 project_code；像「以交易系统生成编号为准」这类
    合法表述会被漏掉，导致所有模板章残留【待填写：项目编号】，这里按原文兜底补一次。"""
    for page_no in sorted(texts):
        text = texts.get(page_no) or ""
        for m in _PROJECT_CODE_RE.finditer(text):
            value = " ".join(m.group(1).split()).strip(" （）()")
            if not _valid_project_code(value):
                continue
            line_start = text.rfind("\n", 0, m.start()) + 1
            line_end = text.find("\n", m.end())
            quote = text[line_start : line_end if line_end != -1 else len(text)].strip()
            return FactItem(
                fact_key="project_code",
                value=value[:40],
                page=page_no,
                source_quote=quote[:160],
                state="ok",
            )
    return None


def _repair_project_code(result: FactSet, texts: dict[int, str]) -> None:
    existing = next((f for f in result.facts if f.fact_key == "project_code" and f.state == "ok"), None)
    if existing is not None and _valid_project_code(existing.value):
        return
    found = _scan_project_code(texts)
    if found is not None:
        result.facts = [f for f in result.facts if f.fact_key != "project_code"] + [found]
    elif existing is not None:
        # 宁可不展示，也不把“4.采购方式：公开招标”当成项目编号回填到所有格式章。
        result.facts = [f for f in result.facts if f.fact_key != "project_code"]


def _int(v: object) -> int | None:
    try:
        return int(v)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _float(v: object) -> float | None:
    try:
        return float(v)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None

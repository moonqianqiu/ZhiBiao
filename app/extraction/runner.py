"""抽取编排：路由 → 分窗 → 逐模块调模型 → 校验 → 合并。"""

from __future__ import annotations

from collections.abc import Callable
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


def _merge(result: FactSet) -> None:
    best: dict[str, FactItem] = {}
    for f in result.facts:
        cur = best.get(f.fact_key)
        if cur is None or _fact_rank(f) > _fact_rank(cur):
            best[f.fact_key] = f
    result.facts = [best[k] for k in FACT_KEYS if k in best]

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


def _fact_rank(f: FactItem) -> tuple[int, int]:
    return (1 if f.state == "ok" else 0, len(f.value))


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

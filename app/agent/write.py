"""写作子 Agent：逐章组装 ContextPack 并生成正文；非 llm 章节复用现有分支。"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

from app.agent.context import section_score_block, write_user_prompt
from app.config import Settings
from app.generation.blocks import (
    blocks_to_text,
    find_page_by_title,
    quoted_blocks,
    split_paragraphs,
)
from app.generation.branches import (
    base_draft,
    build_placeholder_blocks,
    build_quoted_fallback,
    build_template_blocks,
)
from app.generation.commitments import (
    FALLBACK_WARNING,
    ensure_commitment_clauses,
    extract_fact_values,
    is_commitment_carrier,
)
from app.generation.dto import SectionDraft
from app.generation.postprocess import postprocess
from app.llm.client import LLMClient, LLMUnavailable
from app.rules.context import FactView

log = logging.getLogger("zhibiao.agent.write")

PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "write.md"


def facts_view(extract: dict[str, Any]) -> dict[str, FactView]:
    return {
        f["fact_key"]: FactView(
            key=f["fact_key"],
            value=f.get("value") or "",
            unit=f.get("unit"),
            state=f.get("state") or "ok",
            page=f.get("page"),
        )
        for f in extract.get("facts", [])
        if isinstance(f, dict) and f.get("fact_key")
    }


def _llm_call(
    *,
    title: str,
    user: str,
    llm: LLMClient,
    cfg: Settings,
    extra: str = "",
) -> tuple[str, list[str], str]:
    system = PROMPT_PATH.read_text(encoding="utf-8")
    prompt = f"{user}\n\n{extra}" if extra else user
    retries = max(0, int(getattr(cfg, "gen_section_retries", 1) or 0))
    try:
        for attempt in range(retries + 1):
            try:
                body = llm.call_text(system, prompt, max_tokens=cfg.gen_max_tokens)
                return body, [], "ok"
            except LLMUnavailable:
                if attempt >= retries:
                    raise
                time.sleep(2)
    except LLMUnavailable as exc:
        draft_line = f"（{title}：模型暂不可用，已降级为结构草稿，需人工补写或重跑。原因：{exc}）"
        body = "\n".join(
            [
                draft_line,
                "",
                "本章拟写要点：",
                "【待填写：按招标文件评分标准与本项目台账人工补写】",
            ]
        )
        return body, ["模型不可用，已降级为结构草稿"], "degraded"


def write_section(
    sec: dict[str, Any],
    *,
    extract: dict[str, Any],
    outline: dict[str, Any],
    parse: dict[str, Any] | None,
    llm: LLMClient | None,
    cfg: Settings,
    neighbor_rows: list[Any] | None,
    bidder_text: str,
    decision_text: str,
    material_block: str = "",
    citations: list[dict[str, Any]] | None = None,
    neighbor_text: str = "",
    force_degraded: bool = False,
) -> SectionDraft:
    """按章节策略写作；llm 章节使用完整 ContextPack，其余复用现有确定性分支。"""
    started = time.perf_counter()
    seq = int(sec.get("seq") or 0)
    title = str(sec.get("title") or "")
    strategy = str(sec.get("strategy") or "llm")
    target_words = int(sec.get("target_words") or cfg.outline_words_llm)
    source_page = sec.get("source_page")
    facts = facts_view(extract)
    warnings: list[str] = []
    status = "ok"
    blocks: list[dict] = []
    draft_citations = list(citations or []) if strategy == "llm" else []

    if strategy == "heading":
        warnings = ["格式汇编总标题，正文由下属表单组成"]
    elif strategy == "quoted":
        pages = {p["page_no"]: p for p in (parse or {}).get("pages", [])}
        tables: dict[int, dict] = {}
        for p in (parse or {}).get("pages", []):
            for t in p.get("tables", []):
                tables[t["index"]] = t
        source_blocks = None
        page_no = source_page or find_page_by_title(title, pages)
        if page_no and not source_page:
            source_page = int(page_no)
        if page_no and int(page_no) in pages:
            stop_pages = {
                int(s["source_page"])
                for s in (outline or {}).get("sections", [])
                if s.get("source_page")
            }
            source_blocks = quoted_blocks(
                title, int(page_no), pages, tables, stop_pages=stop_pages
            ) or None
        if source_blocks:
            blocks = source_blocks
        else:
            blocks, warnings = build_quoted_fallback(title, source_page)
            status = "degraded"
        _plain, more, _ = postprocess(
            blocks_to_text(blocks), target_words, cfg, check_length=False, check_banned=False
        )
        warnings += more
    elif strategy == "template":
        blocks, warnings = build_template_blocks(title, facts)
        _plain, more, _ = postprocess(
            blocks_to_text(blocks), target_words, cfg, check_length=False
        )
        warnings += more
    elif strategy == "placeholder":
        blocks = build_placeholder_blocks(title, source_page)
        _plain, more, _ = postprocess(
            blocks_to_text(blocks), target_words, cfg, check_length=False, check_banned=False
        )
        warnings += more
    elif force_degraded:
        body = _degraded_body(title, "该章节暂未完成模型写作")
        warnings = ["已降级为结构草稿，需人工补写或重跑"]
        status = "degraded"
        blocks = split_paragraphs(body)
    else:
        if llm is None:
            raise ValueError("llm 章节需要 LLMClient")
        user = write_user_prompt(
            extract=extract,
            outline=outline,
            seq=seq,
            title=title,
            strategy=strategy,
            target_words=target_words,
            material_block=material_block,
            neighbor_text=neighbor_text,
            bidder_text=bidder_text,
            decision_text=decision_text,
            cfg=cfg,
        )
        body, warnings, status = _llm_call(title=title, user=user, llm=llm, cfg=cfg)
        body, more, processed = postprocess(body, target_words, cfg)
        warnings += more
        if processed == "failed" and any("禁用词" in w for w in more):
            body2, warnings2, status2 = _llm_call(
                title=title,
                user=user,
                llm=llm,
                cfg=cfg,
                extra="上一版正文出现了“废标/无效投标”这类词，本版严禁出现，直接删句或改成中性表述。",
            )
            body3, more2, processed2 = postprocess(body2, target_words, cfg)
            if processed2 != "failed":
                body, warnings, status = body3, warnings2 + more2 + ["命中禁用词，已重写一次"], processed2
            else:
                body, warnings, status = body3, warnings + more2 + ["重写后仍命中禁用词"], "failed"
        elif status != "degraded" or processed == "failed":
            status = processed
        if status not in ("degraded", "failed") and is_commitment_carrier(
            title, [section_score_block(extract, outline, seq)]
        ):
            body, patched = ensure_commitment_clauses(body, extract_fact_values(extract))
            if patched:
                warnings.append(FALLBACK_WARNING)
        blocks = split_paragraphs(body)

    body = blocks_to_text(blocks) if blocks else ""
    draft = base_draft(seq, seq, title, strategy, body)
    draft.word_count = len(body)
    draft.status = status  # type: ignore[assignment]
    draft.warnings = warnings
    draft.blocks = blocks
    draft.citations = draft_citations
    draft.elapsed_ms = int((time.perf_counter() - started) * 1000)
    return draft


def _degraded_body(title: str, reason: str) -> str:
    return "\n".join(
        [
            f"（{title}：{reason}，已降级为结构草稿，需人工补写或重跑。）",
            "",
            "本章拟写要点：",
            "【待填写：按招标文件评分标准与本项目台账人工补写】",
        ]
    )


def make_degraded_draft(sec: dict[str, Any], reason: str) -> SectionDraft:
    seq = int(sec.get("seq") or 0)
    title = str(sec.get("title") or "")
    strategy = str(sec.get("strategy") or "llm")
    body = _degraded_body(title, reason)
    blocks = split_paragraphs(body)
    draft = base_draft(seq, seq, title, strategy, body)
    draft.blocks = blocks
    draft.status = "degraded"
    draft.warnings = [f"写作失败，已降级为结构草稿：{reason[:160]}"]
    return draft
"""逐章生成调度。

分支选择只看大纲给的 strategy，不在这里二次判断——大纲已经是唯一的决策点。
模型不可用时，llm 章节降级成结构草稿（标题 + 待填写要点），状态标 degraded，不假装写好了。
"""

from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from app.config import Settings, get_settings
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
    commitment_checklist,
    ensure_commitment_clauses,
    is_commitment_carrier,
)
from app.generation.dto import GenerateResult, SectionDraft
from app.generation.postprocess import postprocess
from app.llm.client import LLMClient, LLMUnavailable
from app.outline.dto import OutlineSection
from app.rules.context import FactView

log = logging.getLogger("zhibiao.generation")

PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "section.md"
_LABELS = {
    "project_name": "项目名称",
    "project_code": "项目编号",
    "tenderer": "招标人",
    "budget": "预算金额",
    "price_cap": "最高投标限价",
    "duration": "工期/服务期",
    "bid_validity": "投标有效期",
    "scope": "招标范围",
    "site": "建设地点",
    "quality_standard": "质量/验收标准",
}


def _facts_block(facts: dict[str, FactView]) -> str:
    lines = []
    for key, label in _LABELS.items():
        f = facts.get(key)
        if f and f.state == "ok" and f.value.strip():
            unit = f" {f.unit}" if f.unit and f.unit not in f.value else ""
            lines.append(f"- {label}：{f.value.strip()}{unit}")
    return "\n".join(lines) or "- （台账信息缺失，正文中用【待填写】占位）"


def _user_prompt(
    sec: OutlineSection,
    facts: dict[str, FactView],
    factors: list[str],
    material_block: str = "",
) -> str:
    wants = "\n".join(f"- {x}" for x in factors) if factors else "- （本章不对应具体评分项，按招标文件常规要求写）"
    material = f"\n\n{material_block}" if material_block.strip() else ""
    checklist = (
        f"\n\n{commitment_checklist(facts)}"
        if sec.strategy == "llm" and is_commitment_carrier(sec.title, factors)
        else ""
    )
    return (
        f"【项目信息】\n{_facts_block(facts)}\n\n"
        f"【本章标题】{sec.title}\n\n"
        f"【本章要应答的评审因素】\n{wants}\n\n"
        f"【目标字数】约 {sec.target_words} 字"
        f"{checklist}"
        f"{material}\n\n"
        "请开始写正文。"
    )


def _llm_body(
    sec: OutlineSection,
    facts: dict[str, FactView],
    factors: list[str],
    llm: LLMClient,
    cfg: Settings,
    extra: str = "",
    material_block: str = "",
) -> tuple[str, list[str], str]:
    system = PROMPT_PATH.read_text(encoding="utf-8")
    user = _user_prompt(sec, facts, factors, material_block)
    if extra:
        user = f"{user}\n\n{extra}"
    try:
        body = llm.call_text(system, user, max_tokens=cfg.gen_max_tokens)
    except LLMUnavailable as exc:
        draft_line = f"（{sec.title}：模型暂不可用，已降级为结构草稿，需人工补写或重跑。原因：{exc}）"
        body = "\n".join(
            [
                draft_line,
                "",
                "本章拟写要点：",
                *[f"【待填写：{x}】" for x in (factors or ["按招标文件要求应答"])],
            ]
        )
        return body, ["模型不可用，已降级为结构草稿"], "degraded"
    return body, [], "ok"


def write_section(
    sec: OutlineSection,
    facts: dict[str, FactView],
    *,
    llm: LLMClient | None = None,
    cfg: Settings | None = None,
    source_blocks: list[dict] | None = None,
    factors: list[str] | None = None,
    material_block: str = "",
    citations: list[dict] | None = None,
) -> SectionDraft:
    cfg = cfg or get_settings()
    factors = factors or []
    started = time.perf_counter()
    warnings: list[str] = []
    status = "ok"
    blocks: list[dict] = []
    draft_citations: list[dict] = list(citations or []) if sec.strategy == "llm" else []

    if sec.strategy == "heading":
        warnings = ["格式汇编总标题，正文由下属表单组成"]
    elif sec.strategy == "quoted":
        if source_blocks:
            blocks = source_blocks
        else:
            blocks, warnings = build_quoted_fallback(sec.title, sec.source_page)
            status = "degraded"
        _plain, more, _ = postprocess(blocks_to_text(blocks), sec.target_words, cfg, check_length=False, check_banned=False)
        warnings += more
    elif sec.strategy == "template":
        blocks, warnings = build_template_blocks(sec.title, facts)
        _plain, more, _ = postprocess(blocks_to_text(blocks), sec.target_words, cfg, check_length=False)
        warnings += more
    elif sec.strategy == "placeholder":
        blocks = build_placeholder_blocks(sec.title)
        _plain, more, _ = postprocess(blocks_to_text(blocks), sec.target_words, cfg, check_length=False, check_banned=False)
        warnings += more
    else:
        if llm is None:
            raise ValueError("llm 分支需要 LLMClient")
        body, warnings, status = _llm_body(
            sec, facts, factors, llm, cfg, material_block=material_block
        )
        body, more, processed = postprocess(body, sec.target_words, cfg)
        warnings += more
        # 命中禁用词时重写一次：把"废标/无效投标"这类词从正文里拿掉
        if processed == "failed" and any("禁用词" in w for w in more):
            body2, warnings2, status2 = _llm_body(
                sec,
                facts,
                factors,
                llm,
                cfg,
                extra="上一版正文出现了“废标/无效投标”这类词，本版严禁出现，改用“未通过评审”以外的中性表述或直接删句。",
                material_block=material_block,
            )
            body3, more2, processed2 = postprocess(body2, sec.target_words, cfg)
            if processed2 != "failed":
                body, warnings, status = body3, warnings2 + more2 + ["命中禁用词，已重写一次"], processed2
            else:
                body, warnings, status = body3, warnings + more2 + ["重写后仍命中禁用词"], "failed"
        elif status != "degraded" or processed == "failed":
            status = processed
        if is_commitment_carrier(sec.title, factors) and status not in ("degraded", "failed"):
            body, patched = ensure_commitment_clauses(body, facts)
            if patched:
                warnings.append(FALLBACK_WARNING)
        blocks = split_paragraphs(body)

    body = blocks_to_text(blocks) if blocks else ""
    draft = base_draft(sec.id, sec.seq, sec.title, sec.strategy, body)
    draft.word_count = len(body)
    draft.status = status  # type: ignore[assignment]
    draft.warnings = warnings
    draft.blocks = blocks
    draft.citations = draft_citations
    draft.elapsed_ms = int((time.perf_counter() - started) * 1000)
    return draft


def write_all(
    sections: list[OutlineSection],
    facts: dict[str, FactView],
    *,
    llm: LLMClient | None = None,
    cfg: Settings | None = None,
    only: set[int] | None = None,
    limit: int | None = None,
    factors_by_section: dict[int, list[str]] | None = None,
    pages: dict[int, dict] | None = None,
    tables: dict[int, dict] | None = None,
    material_blocks: dict[int, str] | None = None,
    citations_by_section: dict[int, list[dict]] | None = None,
    progress=None,
    max_workers: int | None = None,
) -> GenerateResult:
    cfg = cfg or get_settings()
    factors_by_section = factors_by_section or {}
    material_blocks = material_blocks or {}
    citations_by_section = citations_by_section or {}
    picked = [s for s in sections if only is None or s.seq in only][: limit or None]
    section_pages = {int(s.source_page) for s in sections if s.source_page}

    def run_one(sec: OutlineSection) -> SectionDraft:
        started = time.perf_counter()
        try:
            source_blocks = None
            if sec.strategy == "quoted" and pages:
                page_no = sec.source_page or find_page_by_title(sec.title, pages)
                if page_no:
                    source_blocks = quoted_blocks(
                        sec.title, page_no, pages, tables or {}, stop_pages=section_pages
                    ) or None
            return write_section(
                sec,
                facts,
                llm=llm,
                cfg=cfg,
                source_blocks=source_blocks,
                factors=factors_by_section.get(sec.seq, []),
                material_block=material_blocks.get(sec.seq, ""),
                citations=citations_by_section.get(sec.seq, []),
            )
        except Exception as exc:  # noqa: BLE001 - 单章异常降级，不拖垮整本
            log.exception("第 %s 章生成异常，降级为结构草稿", sec.seq)
            blocks = build_placeholder_blocks(sec.title)
            body = blocks_to_text(blocks)
            draft = base_draft(sec.id, sec.seq, sec.title, sec.strategy, body)
            draft.word_count = len(body)
            draft.status = "degraded"
            draft.warnings = [f"章节生成异常，已降级为结构草稿：{type(exc).__name__}: {str(exc)[:200]}"]
            draft.blocks = blocks
            draft.citations = []
            draft.elapsed_ms = int((time.perf_counter() - started) * 1000)
            return draft

    workers = cfg.generation_concurrency if max_workers is None else max_workers
    llm_sections = sum(1 for s in picked if s.strategy == "llm")
    workers = max(1, min(int(workers or 1), max(llm_sections, 1)))

    drafts: list[SectionDraft] = []
    if workers > 1 and len(picked) > 1:
        # 仅模型章节有并行价值；局部章节很快，放同一线程池不影响结果顺序
        results: list[SectionDraft | None] = [None] * len(picked)
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="zhibiao-gen") as pool:
            future_map = {pool.submit(run_one, sec): idx for idx, sec in enumerate(picked)}
            for future in as_completed(future_map):
                idx = future_map[future]
                draft = future.result()
                results[idx] = draft
                if progress:
                    progress(draft)
        drafts = [d for d in results if d is not None]
    else:
        for sec in picked:
            draft = run_one(sec)
            drafts.append(draft)
            if progress:
                progress(draft)

    # 整本生成且大纲里没有任何“承诺/响应类”章节时，把兜底承诺补到第一章模型正文，
    # 避免全 AI 写标漏掉 R14 要求的基本承诺事项。
    if only is None:
        llm_secs = [s for s in picked if s.strategy == "llm"]
        has_carrier = any(
            is_commitment_carrier(s.title, factors_by_section.get(s.seq, [])) for s in llm_secs
        )
        if llm_secs and not has_carrier:
            for draft in drafts:
                if draft.strategy != "llm" or draft.status in ("degraded", "failed"):
                    continue
                body, patched = ensure_commitment_clauses(draft.body, facts)
                if patched:
                    draft.body = body
                    draft.blocks = split_paragraphs(body)
                    draft.word_count = len(body)
                    draft.warnings.append(FALLBACK_WARNING)
                break

    stats: dict[str, float | int] = {
        "sections": len(drafts),
        "ok": sum(1 for d in drafts if d.status == "ok"),
        "degraded": sum(1 for d in drafts if d.status == "degraded"),
        "short": sum(1 for d in drafts if d.status == "short"),
        "failed": sum(1 for d in drafts if d.status == "failed"),
        "chars": sum(d.word_count for d in drafts),
    }
    return GenerateResult(sections=drafts, stats=stats)

"""六阶段流水线：parse → extract → outline → generate → check（export 由 API 单独触发）。

每个阶段结束立刻落库并写一份 JSON 产物到 `data/artifacts/<tender_id>/`，
重跑时先用 `repo.reset_pipeline` 清空，避免半截数据。
"""

from __future__ import annotations

import copy
import json
import re
import shutil
import tempfile
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable
from uuid import UUID, uuid4

from sqlalchemy import delete, select

from app.checks import run_checks
from app.checks.build import build_context
from app.config import PROJECT_ROOT, Settings
from app.core import repo
from app.core.db import SessionLocal
from app.core.models import (
    BidderProfile,
    Extraction,
    Issue,
    Job,
    Page,
    RejectItem,
    RewriteSuggestion,
    ScoreItem,
    Section,
    SectionRevision,
    Tender,
    TenderFact,
)
from app.extraction import extract_all
from app.extraction.runner import MODULES
from app.generation import write_all
from app.generation.blocks import blocks_to_text, tidy_quoted_blocks
from app.llm.client import LLMClient, LLMUnavailable
from app.outline import build_outline
from app.outline.builder import ScoreItemBrief
from app.outline.dto import OutlineSection
from app.outline.forms import FormItem, expand_subforms
from app.services import fill, fill_images, knowledge, ocr, tech_params as tech_service
from app.services.placeholders import replace_occurrence
from app.parsing import parse_tender
from app.parsing.dto import ParsedTender
from app.rules._text import parse_money
from app.rules.context import FactView
from app.services.usage import UsageRecorder, summary as usage_summary

Report = Callable[[int, str], None]

EXPORT_HISTORY_KEEP = 10
REWRITE_PROMPT_PATH = Path(__file__).resolve().parent.parent / "generation" / "prompts" / "rewrite.md"
REWRITE_MODES = {
    "expand": "扩写",
    "polish": "润色",
    "shorten": "缩写",
    "rewrite": "重写",
}

STAGE_LABELS = {
    "parse": "解析 PDF",
    "extract": "抽取台账",
    "outline": "生成大纲",
    "generate": "逐章写作",
    "check": "规则检查",
}


def artifacts_dir(tender_id: UUID) -> Path:
    path = PROJECT_ROOT / "data" / "artifacts" / str(tender_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def read_artifact(tender_id: UUID, name: str) -> dict | None:
    path = artifacts_dir(tender_id) / f"{name}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def clear_artifacts(tender_id: UUID) -> None:
    """删除某项目磁盘上的全部阶段产物，确保同名重跑不会复用旧的 parse/extract/outline/gen。"""
    shutil.rmtree(PROJECT_ROOT / "data" / "artifacts" / str(tender_id), ignore_errors=True)


def _materials(session, tender_id: UUID | None = None) -> dict:
    from app.services import bidder_profiles

    profile = bidder_profiles.profile_for_tender(session, tender_id) if tender_id else session.get(BidderProfile, 1)
    extra = (profile.extra or {}) if profile is not None else {}
    perf = extra.get("performances")
    people = extra.get("personnel")
    return {
        "performances": perf if isinstance(perf, list) else [],
        "personnel": people if isinstance(people, list) else [],
    }


def _tech_params(tender: Tender | None) -> list[dict]:
    if tender is None:
        return []
    return list((tender.meta or {}).get("tech_params") or [])


def _profile_payload(session, tender_id: UUID | None) -> dict | None:
    from app.services import bidder_profiles

    row = bidder_profiles.profile_for_tender(session, tender_id) if tender_id else None
    if row is None:
        return None
    extra = row.extra or {}
    return {
        "company_name": row.company_name or row.name or "",
        "industry": row.industry or extra.get("industry") or "",
        "products": extra.get("products") or [],
        "product_specs": tech_service.normalize_product_specs(extra.get("product_specs") or []),
    }


def tech_params_context(session, tender: Tender) -> dict:
    """当前项目可选的拟投产品（来自绑定投标人资料）与已保存的选择。"""
    from app.services import bidder_profiles

    row = bidder_profiles.profile_for_tender(session, tender)
    extra = (row.extra or {}) if row is not None else {}
    options = tech_service.product_options(extra.get("product_specs") or [])
    valid = {item["key"] for item in options}
    selected: list[str] = []
    for raw in (tender.meta or {}).get("tech_product_refs") or []:
        key = str(raw).strip()
        if key in valid and key not in selected:
            selected.append(key)
    return {"product_options": options, "selected_products": selected}


def auto_generate_tech_params(
    tender_id: UUID,
    cfg: Settings,
    report: Report | None = None,
    *,
    force: bool = False,
    refresh: bool = True,
) -> dict:
    """从采购需求自动提取技术参数、写入 tech_params 并把对照表插入偏离表章节。"""
    report = report or _noop
    parse_json = read_artifact(tender_id, "parse")
    if not parse_json:
        raise RuntimeError("缺少解析产物，请先完成招标文件解析")
    with SessionLocal() as session:
        tender = session.get(Tender, tender_id)
        if tender is None:
            raise RuntimeError("项目不存在")
        existing = _tech_params(tender)
        auto_meta = (tender.meta or {}).get("tech_params_auto") or {}
        if not force and existing:
            return {"items": existing, "warnings": [], "section": {}, "skipped": True, "meta": auto_meta}
        if not force and auto_meta.get("status") in ("ok", "empty"):
            return {"items": existing, "warnings": [], "section": {}, "skipped": True, "meta": auto_meta}
        profile = _profile_payload(session, tender_id)
        if profile is not None:
            ctx = tech_params_context(session, tender)
            profile = {
                **profile,
                "product_specs": tech_service.filter_product_specs(
                    profile.get("product_specs") or [], ctx["selected_products"]
                ),
            }

    llm = LLMClient(cfg, on_usage=UsageRecorder(tender_id))
    llm.stage = "extract"
    if not llm.available:
        raise RuntimeError("LLM 未配置：请检查 .env 的 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL")

    report(86, "提取技术参数：读取采购需求并生成对照表")
    try:
        result = tech_service.extract_tech_params(
            parse_json,
            llm,
            cfg,
            profile=profile,
            progress=lambda m: report(87, m),
        )
    except LLMUnavailable as exc:
        raise RuntimeError(str(exc)) from exc

    rows = result["items"]
    warnings = list(result.get("warnings") or [])
    pages = list(result.get("pages") or [])
    now = datetime.now().isoformat(timespec="seconds")
    section_info: dict = {"seq": None, "title": "", "replaced": False}
    stats: dict = {}

    with SessionLocal() as session, session.begin():
        tender = session.get(Tender, tender_id)
        if tender is None:
            raise RuntimeError("项目不存在")
        previous = _tech_params(tender)
        if not rows:
            meta = {
                **(tender.meta or {}),
                "tech_params_auto": {
                    "status": "empty",
                    "at": now,
                    "rows": 0,
                    "pages": len(pages),
                    "warnings": warnings,
                },
            }
            tender.meta = meta
            return {"items": previous, "warnings": warnings, "section": section_info, "meta": meta["tech_params_auto"], "stats": stats}

        gen = _gen_from_session(session, tender_id)
        section_info = tech_service.apply_tech_rows_to_sections(gen, rows)
        if section_info.get("replaced"):
            seq = int(section_info["seq"])
            section = session.scalar(
                select(Section).where(Section.tender_id == tender_id, Section.seq == seq)
            )
            target = next((s for s in gen.get("sections", []) if int(s.get("seq") or 0) == seq), None)
            if section is not None and target is not None:
                section.blocks = target.get("blocks") or []
                section.body = target.get("body") or ""
                section.word_count = int(target.get("word_count") or 0)
            _save(tender_id, "gen", gen)

        auto_meta = {
            "status": "ok",
            "at": now,
            "rows": len(rows),
            "pages": len(pages),
            "warnings": warnings,
            "section_seq": section_info.get("seq"),
            "section_title": section_info.get("title") or "",
        }
        meta = {
            **(tender.meta or {}),
            "tech_params": rows,
            "tech_params_auto": auto_meta,
        }
        tender.meta = meta
        if refresh:
            extract_json = read_artifact(tender_id, "extract")
            outline_json = read_artifact(tender_id, "outline")
            if extract_json and outline_json:
                check_report = _refresh_checks(session, tender_id, extract_json, outline_json, gen)
                stats = check_report.stats
                auto_meta["stats"] = stats
    return {
        "items": rows,
        "warnings": warnings,
        "section": section_info,
        "meta": auto_meta,
        "stats": stats,
    }


def _save(tender_id: UUID, name: str, payload: dict) -> None:
    path = artifacts_dir(tender_id) / f"{name}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _facts(extraction: dict) -> dict[str, FactView]:
    return {
        f["fact_key"]: FactView(
            key=f["fact_key"],
            value=f.get("value") or "",
            unit=f.get("unit"),
            state=f.get("state") or "ok",
            page=f.get("page"),
        )
        for f in extraction.get("facts", [])
    }


def _factor_of(extraction: dict) -> dict[int, str]:
    return {
        int(s.get("seq") or i + 1): s["factor"]
        for i, s in enumerate(extraction.get("scores", []))
    }


def _noop(_pct: int, _msg: str) -> None:
    pass


def run_ocr(
    tender_id: UUID,
    pdf_path: Path,
    cfg: Settings,
    report: Report = _noop,
    *,
    allow_ai_egress: bool = False,
) -> dict:
    """对主招标文件的扫描页做 OCR，然后自动整本重跑（parse 会合并 OCR 文本）。"""
    ok, reason = ocr.available(cfg)
    if not ok:
        raise ocr.OcrUnavailable(reason)
    if not allow_ai_egress:
        raise ocr.OcrError("需要显式确认：OCR 会把扫描页图片发到第三方，未确认不发")

    prev: dict[str, Any]
    db_pages: list[tuple[int, str]] = []
    with SessionLocal() as session:
        tender = session.get(Tender, tender_id)
        if tender is None:
            raise RuntimeError("招标文件记录不存在")
        prev = (tender.meta or {}).get("ocr") or {}
        rows = session.execute(
            select(Page.page_no, Page.text).where(Page.tender_id == tender_id)
        ).all()
        db_pages = [(int(no), text or "") for no, text in rows]

    # 扫描页判定要和 /ocr 状态接口用同一份文本：入库文本已去掉页眉页脚，
    # 而原始 PDF 文本层里扫描页常只剩「公开公平公正诚信 + 页码」这类页眉页脚（≥6 个汉字），
    # 直接读原始文本层会把它们判成有文本层，OCR 一启动就报“没有需要 OCR 的扫描页”。
    # 同时要求页面上确实有大幅图片：空白页、卷首页、只有「附件：」的标题页不算扫描页。
    if db_pages:
        scanned = ocr.scanned_pages_in_pdf(pdf_path, cfg, texts=db_pages)
    else:
        scanned = ocr.scanned_pages_in_pdf(pdf_path, cfg)
    pending = ocr.pending_scanned(scanned, prev)
    limit = max(int(cfg.ocr_max_pages), 1)
    targets = pending[:limit]
    skipped = max(len(pending) - len(targets), 0)
    if not targets:
        raise ocr.OcrError("没有需要 OCR 的扫描页")

    report(3, f"OCR 扫描页：本轮 {len(targets)} 页（共 {len(pending)} 页待识别）")

    def on_progress(done: int, total: int, page_no: int) -> None:
        report(4 + int(36 * done / max(total, 1)), f"OCR 识别第 {page_no} 页（{done}/{total}）")

    outcome = ocr.recognize(pdf_path, targets, cfg, on_progress=on_progress)
    if not outcome.ok_pages:
        first_error = outcome.failed[0]["error"] if outcome.failed else "模型没有识别出文字"
        raise ocr.OcrError(f"OCR 没有识别出任何文字：{first_error}")

    summary = outcome.summary(
        targets=targets, skipped=skipped, max_pages=limit, dpi=cfg.ocr_render_dpi
    )
    # 缓存供 parse 合并；多轮 OCR 时不能丢上一轮的页
    ocr.merge_cache(
        ocr.tender_cache_path(tender_id, cfg),
        outcome.texts,
        model=outcome.model,
        at=summary["at"],
    )
    with SessionLocal() as session, session.begin():
        tender = session.get(Tender, tender_id)
        if tender is None:
            raise RuntimeError("招标文件记录不存在")
        old = (tender.meta or {}).get("ocr") or {}
        tender.meta = {**(tender.meta or {}), "ocr": ocr.merge_summary(old, summary)}
    report(42, f"OCR 完成：识别 {len(outcome.ok_pages)}/{len(targets)} 页，开始重新解析并重跑整本")

    def sub_report(pct: int, msg: str) -> None:
        report(42 + int(pct * 0.58), msg)

    run_full(tender_id, pdf_path, cfg, sub_report)
    return summary


def run_full(tender_id: UUID, pdf_path: Path, cfg: Settings, report: Report = _noop) -> None:
    """跑完整五阶段（parse/extract/outline/generate/check），失败抛异常由 worker 记失败。"""
    llm = LLMClient(cfg, on_usage=UsageRecorder(tender_id))
    if not llm.available:
        raise RuntimeError("LLM 未配置：请检查 .env 的 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL")

    # ① parse --------------------------------------------------------------
    report(3, "解析 PDF：读文本与章节树")
    started = time.time()
    # 用户确认过的扫描页 OCR 文本：只补无文本层的页，重跑时也不会丢
    ocr_text = ocr.load_cache(ocr.tender_cache_path(tender_id, cfg))
    parsed = parse_tender(pdf_path, cfg, with_tables=True, ocr_text=ocr_text)
    parsed_json = json.loads(parsed.model_dump_json())
    _save(tender_id, "parse", parsed_json)

    with SessionLocal() as session, session.begin():
        repo.reset_pipeline(session, tender_id)
        pages, doc_sections = repo.store_parse(session, tender_id, parsed_json)
        tender = session.get(Tender, tender_id)
        if tender is None:
            raise RuntimeError("招标文件记录不存在")
        tender.page_count = parsed.page_count
        tender.status = "parsed"
        tender.meta = {**(tender.meta or {}), "parse_ms": int((time.time() - started) * 1000)}
    report(20, f"解析完成：{pages} 页、{doc_sections} 章")

    # 纯扫描件（没有文本层、也还没做 OCR）：先别让模型对着空文本“编”台账和大纲，
    # 直接停在已解析，等用户在项目页手动点 OCR 后再整本重跑。
    has_ocr_text = bool(ocr_text)
    is_scanned_pdf = any(w.startswith("scanned_unsupported") for w in parsed.warnings)
    if is_scanned_pdf and not has_ocr_text:
        report(100, "PDF 几乎没有可提取的文字（疑似纯扫描件）：已跳过抽取与生成，请按页面提示先做 OCR")
        return

    # ② extract ------------------------------------------------------------
    llm.stage = "extract"
    report(22, "抽取台账：项目信息 / 资格 / 评分 / 否决 / 格式")
    extraction = extract_all(
        parsed,
        llm,
        cfg,
        progress=lambda m: report(24, f"抽取：{m}"),
    )
    extract_json = json.loads(extraction.model_dump_json())
    # 格式章里常见「四、评审因素和内容响应详情」这种总标题包着多张响应表，
    # 在进入大纲前把子表拆出来，避免整组必填表被总标题过滤掉。
    page_texts = {int(p["page_no"]): str(p.get("text") or "") for p in parsed_json.get("pages", [])}
    original_formats = list(extract_json.get("formats") or [])
    expanded = expand_subforms(
        [FormItem(title=f["title"], page=f.get("page"), requirement=f.get("requirement") or "") for f in original_formats],
        page_texts,
    )
    by_title = {f["title"]: f for f in original_formats}
    extract_json["formats"] = [
        {
            "title": f.title,
            "requirement": (by_title.get(f.title) or {}).get("requirement")
            or "招标文件格式章要求的表单（从总标题拆出）",
            "page": f.page,
        }
        for f in expanded
    ]
    _save(tender_id, "extract", extract_json)

    with SessionLocal() as session, session.begin():
        counts = repo.store_extraction(session, tender_id, extract_json)
        tender = session.get(Tender, tender_id)
        if tender is None:
            raise RuntimeError("招标文件记录不存在")
        tender.status = "extracted"
    report(
        45,
        f"抽取完成：台账 {counts['facts']} / 评分 {counts['scores']} / 否决 {counts['rejects']} / 格式 {counts['formats']}",
    )

    # ③ outline ------------------------------------------------------------
    report(48, "生成大纲：否决条款定骨架、评分项映射章节")
    outline = build_outline(
        [FormItem(title=f["title"], page=f.get("page"), requirement=f.get("requirement") or "") for f in extract_json.get("formats", [])],
        [
            ScoreItemBrief(
                id=int(s.get("seq") or i + 1),
                kind=s.get("kind") or "score",
                factor=s["factor"],
                standard=s.get("standard") or "",
                max_score=float(s["max_score"]) if s.get("max_score") is not None else None,
                page=s.get("page"),
            )
            for i, s in enumerate(extract_json.get("scores", []))
        ],
        facts=_facts(extract_json),
        cfg=cfg,
    )
    outline_json = json.loads(outline.model_dump_json())
    _save(tender_id, "outline", outline_json)
    report(55, f"大纲完成：{len(outline.sections)} 章，评分映射率 {outline.mapping_rate():.0%}")

    # ④ generate -----------------------------------------------------------
    llm.stage = "generate"
    sections = [OutlineSection.model_validate(s) for s in outline_json["sections"]]
    llm_section_count = sum(1 for s in sections if s.strategy == "llm")
    gen_workers = max(
        1,
        min(int(cfg.generation_concurrency or 1), max(llm_section_count, 1)),
    )
    report(
        57,
        f"逐章写作（{gen_workers} 路并行）：照录 / 模板 / 占位 / 模型四条分支"
        if gen_workers > 1
        else "逐章写作：照录 / 模板 / 占位 / 模型四条分支",
    )
    factor_of = _factor_of(extract_json)
    factors_by_section = {
        s.seq: [factor_of[i] for i in s.score_item_ids if i in factor_of] for s in sections
    }
    pages_map = {p["page_no"]: p for p in parsed_json.get("pages", [])}
    tables: dict[int, dict] = {}
    for p in parsed_json.get("pages", []):
        for t in p.get("tables", []):
            tables[t["index"]] = t

    total = max(len(sections), 1)
    done = 0
    started = time.time()

    def on_section(d) -> None:
        nonlocal done
        done += 1
        report(57 + int(28 * done / total), f"写作：{d.seq:02d} {d.title[:24]}（{d.word_count} 字）")

    material_blocks: dict[int, str] = {}
    citations_by_section: dict[int, list[dict]] = {}
    with SessionLocal() as session:
        for sec in sections:
            if sec.strategy != "llm":
                continue
            query = knowledge.build_query(sec.title, factors_by_section.get(sec.seq, []))
            block, citations = knowledge.search_for_generation(session, query, top_k=3, cfg=cfg)
            if block:
                material_blocks[sec.seq] = block
                citations_by_section[sec.seq] = citations

    result = write_all(
        sections,
        _facts(extract_json),
        llm=llm,
        cfg=cfg,
        factors_by_section=factors_by_section,
        pages=pages_map,
        tables=tables,
        material_blocks=material_blocks,
        citations_by_section=citations_by_section,
        progress=on_section,
    )
    gen_json = json.loads(result.model_dump_json())
    by_seq = {s.seq: s for s in sections}
    for sec in gen_json["sections"]:
        src = by_seq.get(sec["seq"])
        if src:
            sec["target_words"] = src.target_words
            sec["score_item_ids"] = list(src.score_item_ids)

    # 按投标人属性处理条件声明函（如非残疾人福利性单位写“无此情形”）
    with SessionLocal() as session:
        from app.services import bidder_profiles

        bidder = bidder_profiles.profile_for_tender(session, tender_id)
        tender_row = session.get(Tender, tender_id)
        quote = ((tender_row.meta or {}).get("quote") or {}) if tender_row is not None else {}
        if bidder is not None:
            profile = {key: str(getattr(bidder, key) or "") for key in fill.PROFILE_FIELDS}
            facts: dict[str, str] = {}
            for fact in session.scalars(select(TenderFact).where(TenderFact.tender_id == tender_id)):
                value = (fact.value or "").strip()
                if not value:
                    continue
                unit = (fact.unit or "").strip()
                if unit and unit not in value:
                    value = f"{value} {unit}"
                facts[fact.fact_key] = value
            for sec in gen_json["sections"]:
                blocks, changed = fill.apply_declaration_choices(
                    sec.get("blocks") or [], profile, facts
                )
                blocks, prompt_changed = fill.fill_form_prompts(
                    blocks, profile, facts, quote=quote
                )
                if changed or prompt_changed:
                    clean = tidy_quoted_blocks(_clean_blocks(blocks))
                    sec["blocks"] = clean
                    sec["body"] = blocks_to_text(clean)
                    sec["word_count"] = len(sec["body"])

    # 从采购需求自动提取技术参数，生成对照表并插入偏离表章节
    report(86, "提取技术参数：读取采购需求并生成对照表")
    tech_rows: list[dict] = []
    tech_auto_meta: dict | None = None
    with SessionLocal() as session:
        profile_payload = _profile_payload(session, tender_id)
    llm.stage = "extract"
    try:
        tech_result = tech_service.extract_tech_params(
            parsed_json,
            llm,
            cfg,
            profile=profile_payload,
            progress=lambda m: report(86, m),
        )
        tech_rows = tech_result["items"]
        tech_section = (
            tech_service.apply_tech_rows_to_sections(gen_json, tech_rows)
            if tech_rows
            else {"seq": None, "title": "", "replaced": False}
        )
        tech_auto_meta = {
            "status": "ok" if tech_rows else "empty",
            "at": datetime.now().isoformat(timespec="seconds"),
            "rows": len(tech_rows),
            "pages": len(tech_result.get("pages") or []),
            "warnings": tech_result.get("warnings") or [],
            "section_seq": tech_section.get("seq"),
            "section_title": tech_section.get("title") or "",
        }
    except Exception as exc:  # noqa: BLE001 - 技术参数提取失败不能拖垮整条生成流水线
        tech_auto_meta = {
            "status": "error",
            "at": datetime.now().isoformat(timespec="seconds"),
            "rows": 0,
            "warnings": [str(exc)],
            "message": str(exc),
        }
        report(86, f"技术参数自动提取跳过：{exc}")

    _save(tender_id, "gen", gen_json)

    with SessionLocal() as session, session.begin():
        chapter_rows = repo.store_generation(session, tender_id, gen_json)
        tender = session.get(Tender, tender_id)
        if tender is None:
            raise RuntimeError("招标文件记录不存在")
        tender.status = "generated"
        meta = {
            **(tender.meta or {}),
            "gen_ms": int((time.time() - started) * 1000),
            "words": sum(int(s.get("word_count") or 0) for s in gen_json["sections"]),
        }
        if tech_rows:
            meta["tech_params"] = tech_rows
        if tech_auto_meta is not None:
            meta["tech_params_auto"] = tech_auto_meta
        tender.meta = meta
    report(88, f"写作完成：{chapter_rows} 章 / {sum(int(s.get('word_count') or 0) for s in gen_json['sections'])} 字")

    # ⑤ check --------------------------------------------------------------
    report(90, "规则检查：24 条三态")
    with SessionLocal() as session:
        materials = _materials(session, tender_id)
        tender_row = session.get(Tender, tender_id)
        quote = (tender_row.meta or {}).get("quote") if tender_row is not None else None
        tech_params = _tech_params(tender_row)
        export_check = (tender_row.meta or {}).get("export_check") if tender_row is not None else None
    check_ctx = build_context(
        extract_json,
        outline_json,
        gen_json,
        quote=quote,
        materials=materials,
        tech_params=tech_params,
        export_check=export_check,
    )
    check_report = run_checks(check_ctx)

    with SessionLocal() as session, session.begin():
        db_ids = {
            s.seq: s.id
            for s in session.scalars(select(Section).where(Section.tender_id == tender_id))
        }
        id_to_seq = {s["id"]: s["seq"] for s in outline_json.get("sections", [])}
        section_map = {oid: db_ids[seq] for oid, seq in id_to_seq.items() if seq in db_ids}
        issue_rows = repo.store_issues(
            session, tender_id, check_report.model_dump(mode="json"), section_map
        )
        tender = session.get(Tender, tender_id)
        if tender is None:
            raise RuntimeError("招标文件记录不存在")
        tender.status = "ready"
        tender.meta = {
            **(tender.meta or {}),
            "can_export": check_report.can_export,
            "issue_stats": check_report.stats,
            "llm": usage_summary(session, tender_id),
        }

    blockers = int(check_report.stats.get("must_fix", 0))
    report(100, f"检查完成：{issue_rows} 条结果，{blockers} 条必须修" if blockers else f"检查完成：{issue_rows} 条结果")


def _gen_from_session(session, tender_id: UUID) -> dict:
    rows = session.scalars(
        select(Section).where(Section.tender_id == tender_id).order_by(Section.seq)
    ).all()
    if not rows:
        raise RuntimeError("还没有生成章节，无法导出")
    return {
        "sections": [
            {
                "seq": s.seq,
                "title": s.title,
                "strategy": s.strategy,
                "body": s.body,
                "word_count": s.word_count,
                "target_words": s.target_words,
                "blocks": s.blocks or [],
                "citations": s.citations or [],
            }
            for s in rows
        ]
    }


def load_gen(tender_id: UUID) -> dict:
    """把库里的章节还原成 generation 阶段的 JSON 结构。"""
    with SessionLocal() as session:
        return _gen_from_session(session, tender_id)


def _refresh_checks(
    session,
    tender_id: UUID,
    extract_json: dict,
    outline_json: dict,
    gen: dict,
    content_changed: bool = False,
    mark_ai_review_stale: bool = True,
):
    tender = session.get(Tender, tender_id)
    quote = (tender.meta or {}).get("quote") if tender is not None else None
    materials = _materials(session, tender_id)
    tech_params = _tech_params(tender)
    export_check = (tender.meta or {}).get("export_check") if tender is not None else None
    ai_review = (tender.meta or {}).get("ai_review") if tender is not None else None
    if content_changed and isinstance(export_check, dict) and export_check.get("at"):
        # 正文改过，上一次导出的页码证据就不代表现在这份稿子了；
        # 不删记录，标成 stale，R19 据此回到“需重新核对”。
        export_check = {
            "stale": True,
            "previous_at": export_check.get("at"),
            "stale_reason": "正文在导出后发生了变更",
        }
    if (
        content_changed
        and mark_ai_review_stale
        and isinstance(ai_review, dict)
        and ai_review.get("at")
        and not ai_review.get("stale")
    ):
        # 独立审查结果保留展示，但标注已过期，提醒重新审查
        ai_review = {
            **ai_review,
            "stale": True,
            "stale_reason": "正文在审查后发生了变更",
        }
    report = run_checks(
        build_context(
            extract_json,
            outline_json,
            gen,
            quote=quote,
            materials=materials,
            tech_params=tech_params,
            export_check=export_check,
        )
    )
    session.execute(delete(Issue).where(Issue.tender_id == tender_id))
    db_ids = {
        s.seq: s.id
        for s in session.scalars(select(Section).where(Section.tender_id == tender_id))
    }
    id_to_seq = {s["id"]: s["seq"] for s in outline_json.get("sections", [])}
    section_map = {oid: db_ids[seq] for oid, seq in id_to_seq.items() if seq in db_ids}
    repo.store_issues(session, tender_id, report.model_dump(mode="json"), section_map)

    if tender is not None:
        meta = {
            **(tender.meta or {}),
            "can_export": report.can_export,
            "issue_stats": report.stats,
            "llm": usage_summary(session, tender_id),
        }
        if content_changed and isinstance(export_check, dict) and export_check.get("stale"):
            meta["export_check"] = export_check
        if content_changed and isinstance(ai_review, dict) and ai_review.get("stale"):
            meta["ai_review"] = ai_review
        tender.meta = meta
    return report


def _clean_blocks(blocks: list[dict]) -> list[dict]:
    """只保留非空段落和非空表格行，表格补齐为矩形。"""
    out: list[dict] = []
    for block in blocks:
        kind = block.get("type")
        if kind == "text":
            text = str(block.get("text") or "").strip()
            if text:
                out.append({"type": "text", "text": text})
        elif kind == "table":
            rows = [[str(cell or "") for cell in row] for row in block.get("rows") or []]
            rows = [row for row in rows if any(cell.strip() for cell in row)]
            if not rows:
                continue
            width = max(len(row) for row in rows)
            if width > 20 or len(rows) > 100:
                raise RuntimeError("表格过大（最多 100 行 × 20 列）")
            out.append({"type": "table", "rows": [row + [""] * (width - len(row)) for row in rows]})
        else:
            raise RuntimeError(f"不支持的块类型：{kind}")
    if len(out) > 300:
        raise RuntimeError("章节内容过长（最多 300 块）")
    return out


MAX_REVISIONS = 20


def _snapshot(session, row: Section, source: str) -> int:
    """保存前留一份当前内容的快照，只保留最近 20 版；返回新快照的 id。"""
    revision = SectionRevision(
        section_id=row.id,
        tender_id=row.tender_id,
        version=row.version,
        source=source,
        word_count=row.word_count,
        blocks=row.blocks or [],
    )
    session.add(revision)
    session.flush()
    ids = session.scalars(
        select(SectionRevision.id)
        .where(SectionRevision.section_id == row.id)
        .order_by(SectionRevision.id.desc())
    ).all()
    if len(ids) > MAX_REVISIONS:
        session.execute(delete(SectionRevision).where(SectionRevision.id.in_(ids[MAX_REVISIONS:])))
    return int(revision.id)


def update_section(
    tender_id: UUID,
    section_id: int,
    blocks: list[dict],
    expected_version: int | None = None,
    title: str | None = None,
    source: str = "manual",
    citations: list[dict] | None = None,
) -> dict:
    """手工编辑一章（段落与表格单元格），保存后重算整份检查。"""
    extract_json = read_artifact(tender_id, "extract")
    outline_json = read_artifact(tender_id, "outline")
    if not (extract_json and outline_json):
        raise RuntimeError("缺少阶段产物（extract/outline），请整体重跑")

    clean = _clean_blocks(blocks)
    body = blocks_to_text(clean)
    word_count = len(body)
    new_title = (title or "").strip()
    if len(new_title) > 200:
        raise RuntimeError("章节标题过长（最多 200 字）")

    with SessionLocal() as session, session.begin():
        row = session.get(Section, section_id)
        if row is None or row.tender_id != tender_id:
            raise RuntimeError("章节不存在")
        if expected_version is not None and row.version != expected_version:
            raise RuntimeError(
                f"这一章已被修改（当前 v{row.version}，你提交的是 v{expected_version}），请刷新后再保存"
            )
        _snapshot(session, row, source)
        if new_title and new_title != row.title:
            row.title = new_title
            for item in outline_json.get("sections", []):
                if item.get("seq") == row.seq:
                    item["title"] = new_title
            _save(tender_id, "outline", outline_json)
        row.blocks = clean
        row.body = body
        row.word_count = word_count
        row.blocking_issues = []
        if citations is not None:
            row.citations = citations
        row.version += 1
        session.flush()

        gen = _gen_from_session(session, tender_id)
        _save(tender_id, "gen", gen)
        _refresh_checks(session, tender_id, extract_json, outline_json, gen, content_changed=True)

        return {
            "id": row.id,
            "seq": row.seq,
            "title": row.title,
            "strategy": row.strategy,
            "word_count": row.word_count,
            "version": row.version,
        }


def fill_placeholder(
    tender_id: UUID,
    section_id: int,
    version: int,
    block_index: int,
    pattern: str,
    value: str,
    row: int | None = None,
    col: int | None = None,
    occurrence: int = 0,
    offset: int | None = None,
) -> dict:
    """逐条填入：只改待填清单里指到的那一个空，其余内容不动。

    同一个 pattern 在一段里出现多次时用 occurrence 指定第几处（0 起）；
    多行文本（段落块）会按换行拆成多个段落，表格单元格里的换行压成空格。
    """
    clean_value = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not clean_value:
        raise RuntimeError("填入内容不能为空")
    if len(clean_value) > 2000:
        raise RuntimeError("填入内容过长（最多 2000 字）")
    for filename in fill_images.marker_files(clean_value):
        if fill_images.resolve(tender_id, filename) is None:
            raise RuntimeError("签章图片不存在或已失效，请重新上传")

    with SessionLocal() as session:
        section = session.get(Section, section_id)
        if section is None or section.tender_id != tender_id:
            raise RuntimeError("章节不存在")
        if section.version != version:
            raise RuntimeError(
                f"这一章已被修改（当前 v{section.version}，你提交的是 v{version}），请刷新后再填"
            )
        blocks = copy.deepcopy(section.blocks or [])

    if block_index < 0 or block_index >= len(blocks):
        raise RuntimeError("段落位置已变化，请刷新待填清单")
    block = blocks[block_index]
    if block.get("type") == "table":
        rows = block.get("rows") or []
        if (
            row is None
            or col is None
            or row < 0
            or col < 0
            or row >= len(rows)
            or col >= len(rows[row])
        ):
            raise RuntimeError("表格位置已变化，请刷新待填清单")
        current = str(rows[row][col] or "")
        if clean_value == pattern:
            raise RuntimeError("填入内容与原占位符相同")
        rows[row][col] = replace_occurrence(
            current, pattern, " ".join(clean_value.split("\n")), occurrence, offset=offset
        )
    else:
        current = str(block.get("text") or "")
        if clean_value == pattern:
            raise RuntimeError("填入内容与原占位符相同")
        replaced = replace_occurrence(current, pattern, clean_value, occurrence, offset=offset)
        if "\n" in clean_value:
            new_blocks = [
                {"type": "text", "text": line.strip()}
                for line in replaced.split("\n")
                if line.strip()
            ]
            blocks[block_index : block_index + 1] = new_blocks or [{"type": "text", "text": replaced}]
        else:
            block["text"] = replaced

    return update_section(tender_id, section_id, blocks, expected_version=version, source="fill")


def set_quote(tender_id: UUID, total: str, items: list[str]) -> dict:
    """录入投标总价与分项报价，重算 R15/R16；数据存在 tender.meta.quote，不新增表。"""
    clean_total = (total or "").strip()
    clean_items = [str(x).strip() for x in (items or []) if str(x).strip()]
    if len(clean_items) > 50:
        raise RuntimeError("分项报价最多 50 条")
    if clean_total and parse_money(clean_total) is None:
        raise RuntimeError(f"总价无法解析为金额：{clean_total!r}")
    for item in clean_items:
        if parse_money(item) is None:
            raise RuntimeError(f"分项报价无法解析出金额：{item!r}")

    extract_json = read_artifact(tender_id, "extract")
    outline_json = read_artifact(tender_id, "outline")
    gen = read_artifact(tender_id, "gen")
    if not (extract_json and outline_json and gen):
        raise RuntimeError("缺少阶段产物（extract/outline/gen），请整体重跑")

    with SessionLocal() as session, session.begin():
        tender = session.get(Tender, tender_id)
        if tender is None:
            raise RuntimeError("项目不存在")
        tender.meta = {**(tender.meta or {}), "quote": {"total": clean_total, "items": clean_items}}
        report = _refresh_checks(session, tender_id, extract_json, outline_json, gen)
        return {"total": clean_total, "items": clean_items, "stats": report.stats}


def set_tech_params(tender_id: UUID, items: list[dict]) -> dict:
    """录入项目级技术参数对照表，重算 R12；存 tender.meta.tech_params。"""
    allowed = {"none", "positive", "negative", "unknown", "无偏离", "正偏离", "负偏离", "待核", ""}
    clean: list[dict] = []
    for raw in items or []:
        item = str(raw.get("item") or "").strip()
        if not item:
            continue
        deviation = str(raw.get("deviation") or "unknown").strip()
        if deviation not in allowed:
            raise RuntimeError(f"偏离结论不合法：{deviation!r}")
        clean.extend(
            tech_service.normalize_tech_items(
                [
                    {
                        "item": item,
                        "required": str(raw.get("required") or "").strip(),
                        "offered": str(raw.get("offered") or "").strip(),
                        "deviation": deviation,
                        "source": str(raw.get("source") or "").strip(),
                        "needs_actual_value": raw.get("needs_actual_value"),
                        "product_ref": str(raw.get("product_ref") or "").strip(),
                    }
                ]
            )
        )
    if len(clean) > tech_service.MAX_TECH_PARAMS:
        raise RuntimeError(f"技术参数最多 {tech_service.MAX_TECH_PARAMS} 条")

    extract_json = read_artifact(tender_id, "extract")
    outline_json = read_artifact(tender_id, "outline")
    gen = read_artifact(tender_id, "gen")
    if not (extract_json and outline_json and gen):
        raise RuntimeError("缺少阶段产物（extract/outline/gen），请整体重跑")

    with SessionLocal() as session, session.begin():
        tender = session.get(Tender, tender_id)
        if tender is None:
            raise RuntimeError("项目不存在")
        tender.meta = {**(tender.meta or {}), "tech_params": clean}
        report = _refresh_checks(session, tender_id, extract_json, outline_json, gen)
        return {"items": clean, "stats": report.stats}


def save_tech_product_selection(tender_id: UUID, selected_products: list[str]) -> dict:
    """保存本项目选用的产品，并按所选产品参数重新匹配未手改的技术参数行。"""
    with SessionLocal() as session, session.begin():
        tender = session.get(Tender, tender_id)
        if tender is None:
            raise RuntimeError("项目不存在")
        ctx = tech_params_context(session, tender)
        valid = {item["key"] for item in ctx["product_options"]}
        clean: list[str] = []
        for raw in selected_products or []:
            key = str(raw).strip()
            if key in valid and key not in clean:
                clean.append(key)
        tender.meta = {**(tender.meta or {}), "tech_product_refs": clean}
    return apply_profile_specs_to_existing(tender_id, refresh=True)


def apply_profile_specs_to_existing(tender_id: UUID, *, refresh: bool = True) -> dict:
    """把绑定资料里的产品参数匹配到当前项目技术参数；手改行保持不动。"""
    from app.services import bidder_profiles

    extract_json = read_artifact(tender_id, "extract")
    outline_json = read_artifact(tender_id, "outline")
    gen = read_artifact(tender_id, "gen")
    if not (extract_json and outline_json and gen):
        raise RuntimeError("缺少阶段产物（extract/outline/gen），请整体重跑")
    now = datetime.now().isoformat(timespec="seconds")
    with SessionLocal() as session, session.begin():
        tender = session.get(Tender, tender_id)
        if tender is None:
            raise RuntimeError("项目不存在")
        meta = dict(tender.meta or {})
        ctx = tech_params_context(session, tender)
        profile_row = bidder_profiles.profile_for_tender(session, tender)
        extra = (profile_row.extra or {}) if profile_row is not None else {}
        specs = tech_service.filter_product_specs(
            extra.get("product_specs") or [], ctx["selected_products"]
        )
        rows = tech_service.normalize_tech_items(meta.get("tech_params") or [])
        matched_count = 0
        for row in rows:
            if row.get("source") == "manual":
                continue
            matched = tech_service.match_product_spec(row["item"], row["required"], specs)
            if matched is not None:
                row["offered"] = tech_service.format_profile_offered(matched, row["required"])
                row["deviation"] = "none"
                row["source"] = "profile"
                row["needs_actual_value"] = False
                row["product_ref"] = tech_service.product_ref_label(matched)
                matched_count += 1
            elif row.get("source") == "profile" or not row.get("offered"):
                fallback = f"满足：{row['required']}" if row["required"] else ""
                row["offered"] = fallback
                row["source"] = "default"
                row["needs_actual_value"] = bool(fallback) and tech_service.needs_actual_value(
                    row["item"], row["required"]
                )
                row["product_ref"] = ""

        section_info = tech_service.apply_tech_rows_to_sections(gen, rows)
        if section_info.get("replaced"):
            seq = int(section_info["seq"])
            section = session.scalar(
                select(Section).where(Section.tender_id == tender_id, Section.seq == seq)
            )
            target = next(
                (item for item in gen.get("sections", []) if int(item.get("seq") or 0) == seq),
                None,
            )
            if section is not None and target is not None:
                section.blocks = target.get("blocks") or []
                section.body = target.get("body") or ""
                section.word_count = int(target.get("word_count") or 0)
            _save(tender_id, "gen", gen)

        meta["tech_params"] = rows
        auto_meta = dict(meta.get("tech_params_auto") or {})
        auto_meta["applied_at"] = now
        auto_meta["matched_profile"] = matched_count
        meta["tech_params_auto"] = auto_meta
        tender.meta = meta
        stats: dict = {}
        if refresh:
            check_report = _refresh_checks(session, tender_id, extract_json, outline_json, gen)
            stats = check_report.stats
        return {
            "items": rows,
            "stats": stats,
            "section": section_info,
            "matched": matched_count,
            **ctx,
        }


def set_materials(performances: list[dict], personnel: list[dict], *, profile_id: int = 1) -> dict:
    """保存某份投标人资料的业绩/人员素材，并重算所有已有产物的项目检查。"""
    def clean_rows(rows: list[dict], keys: tuple[str, ...]) -> list[dict]:
        out = []
        for raw in rows or []:
            row = {k: str(raw.get(k) or "").strip() for k in keys}
            if any(row.values()):
                out.append(row)
        return out

    perf = clean_rows(
        performances, ("name", "amount", "completed_at", "proof")
    )
    people = clean_rows(personnel, ("name", "role", "cert_no", "cert_expiry"))
    if len(perf) > 100 or len(people) > 100:
        raise RuntimeError("业绩和人员各最多 100 条")

    with SessionLocal() as session, session.begin():
        active = session.scalar(
            select(Job).where(Job.status.in_(("pending", "running"))).limit(1)
        )
        if active is not None:
            raise RuntimeError("有任务在跑，等它结束再改素材库")
        profile = session.get(BidderProfile, profile_id)
        if profile is None:
            profile = BidderProfile(id=profile_id, name="默认投标人资料")
            session.add(profile)
        profile.extra = {
            **(profile.extra or {}),
            "performances": perf,
            "personnel": people,
        }

    rechecked = refresh_all_checks()
    return {
        "performances": perf,
        "personnel": people,
        "rechecked": rechecked,
        "stats": {"performances": len(perf), "personnel": len(people)},
    }


def refresh_all_checks() -> int:
    """素材库变化后重算所有能读到三份产物的项目；没有产物的项目跳过。"""
    with SessionLocal() as session:
        tender_ids = list(session.scalars(select(Tender.id)))
    count = 0
    for tender_id in tender_ids:
        extract_json = read_artifact(tender_id, "extract")
        outline_json = read_artifact(tender_id, "outline")
        gen = read_artifact(tender_id, "gen")
        if not (extract_json and outline_json and gen):
            continue
        with SessionLocal() as session, session.begin():
            _refresh_checks(session, tender_id, extract_json, outline_json, gen)
        count += 1
    return count


def apply_fills(tender_id: UUID, items: list[dict]) -> dict:
    """把建议值批量填回章节：逐章留快照、递增版本，最后只重算一次检查。"""
    if not items:
        return {"sections": 0, "replaced": 0}

    extract_json = read_artifact(tender_id, "extract")
    outline_json = read_artifact(tender_id, "outline")
    if not (extract_json and outline_json):
        raise RuntimeError("缺少阶段产物（extract/outline），请整体重跑")

    grouped: dict[int, list[dict]] = {}
    for item in items:
        grouped.setdefault(int(item["section_id"]), []).append(item)

    changed_sections: list[int] = []
    replaced = 0
    with SessionLocal() as session, session.begin():
        for section_id, group in grouped.items():
            row = session.get(Section, section_id)
            if row is None or row.tender_id != tender_id:
                continue
            blocks = copy.deepcopy(row.blocks or [])
            changed = 0
            # 同一块里按 offset 从大到小替换：后面的改动不会让前面的下标漂移；
            # 没有 offset 的旧调用退回 occurrence 倒序。
            for item in sorted(
                group,
                key=lambda it: (
                    -int(it.get("offset") or 0),
                    -int(it.get("occurrence") or 0),
                ),
            ):
                index = item.get("block_index")
                pattern = str(item.get("pattern") or "")
                value = str(item.get("value") or "")
                occurrence = int(item.get("occurrence") or 0)
                offset = item.get("offset")
                offset = int(offset) if offset is not None else None
                if index is None or not pattern or not value:
                    continue
                if index < 0 or index >= len(blocks):
                    continue
                block = blocks[index]
                try:
                    if block.get("type") == "text":
                        text = str(block.get("text") or "")
                        block["text"] = replace_occurrence(text, pattern, value, occurrence, offset=offset)
                        changed += 1
                    elif block.get("type") == "table":
                        r, c = item.get("row"), item.get("col")
                        rows = block.get("rows") or []
                        if (
                            r is None
                            or c is None
                            or r < 0
                            or c < 0
                            or r >= len(rows)
                            or c >= len(rows[r])
                        ):
                            continue
                        cell = str(rows[r][c] or "")
                        rows[r][c] = replace_occurrence(cell, pattern, value, occurrence, offset=offset)
                        changed += 1
                except RuntimeError:
                    continue
            if not changed:
                continue

            clean = tidy_quoted_blocks(_clean_blocks(blocks))
            body = blocks_to_text(clean)
            _snapshot(session, row, "autofill")
            row.blocks = clean
            row.body = body
            row.word_count = len(body)
            row.blocking_issues = []
            row.version += 1
            changed_sections.append(row.seq)
            replaced += changed

        if changed_sections:
            session.flush()
            gen = _gen_from_session(session, tender_id)
            _save(tender_id, "gen", gen)
            _refresh_checks(session, tender_id, extract_json, outline_json, gen, content_changed=True)

    return {"sections": len(changed_sections), "replaced": replaced, "seqs": changed_sections}


def apply_profile_choices(tender_id: UUID, *, refresh: bool = True) -> dict:
    """按投标人资料里的属性自动处理条件声明函（残疾人福利性单位等）。"""
    extract_json = read_artifact(tender_id, "extract")
    outline_json = read_artifact(tender_id, "outline")
    gen = read_artifact(tender_id, "gen")
    if not (extract_json and outline_json and gen):
        return {"sections": 0, "replaced": 0, "seqs": []}
    with SessionLocal() as session, session.begin():
        from app.services import bidder_profiles

        bidder = bidder_profiles.profile_for_tender(session, tender_id)
        if bidder is None:
            return {"sections": 0, "replaced": 0, "seqs": []}
        tender_row = session.get(Tender, tender_id)
        quote = ((tender_row.meta or {}).get("quote") or {}) if tender_row is not None else {}
        profile = {key: str(getattr(bidder, key) or "") for key in fill.PROFILE_FIELDS}
        facts: dict[str, str] = {}
        for fact in session.scalars(select(TenderFact).where(TenderFact.tender_id == tender_id)):
            value = (fact.value or "").strip()
            if not value:
                continue
            unit = (fact.unit or "").strip()
            if unit and unit not in value:
                value = f"{value} {unit}"
            facts[fact.fact_key] = value
        rows = list(
            session.scalars(select(Section).where(Section.tender_id == tender_id).order_by(Section.seq))
        )
        changed_sections: list[int] = []
        replaced = 0
        for row in rows:
            blocks, changed = fill.apply_declaration_choices(row.blocks or [], profile, facts)
            blocks, prompt_changed = fill.fill_form_prompts(
                blocks, profile, facts, quote=quote
            )
            if not changed and not prompt_changed:
                continue
            changed += prompt_changed
            clean = tidy_quoted_blocks(_clean_blocks(blocks))
            body = blocks_to_text(clean)
            _snapshot(session, row, "autofill_choice")
            row.blocks = clean
            row.body = body
            row.word_count = len(body)
            row.blocking_issues = []
            row.version += 1
            changed_sections.append(row.seq)
            replaced += changed
        if changed_sections:
            session.flush()
            gen_new = _gen_from_session(session, tender_id)
            _save(tender_id, "gen", gen_new)
            if refresh:
                _refresh_checks(session, tender_id, extract_json, outline_json, gen_new, content_changed=True)
    return {"sections": len(changed_sections), "replaced": replaced, "seqs": changed_sections}


def rerun_extract(
    tender_id: UUID, module: str, cfg: Settings, report: Report | None = None
) -> dict:
    """只重跑一个抽取模块，合并回台账后重算检查。"""
    if module not in MODULES:
        raise RuntimeError(f"未知抽取模块：{module}")
    parse_json = read_artifact(tender_id, "parse")
    extract_json = read_artifact(tender_id, "extract")
    outline_json = read_artifact(tender_id, "outline")
    if not (parse_json and extract_json and outline_json):
        raise RuntimeError("缺少阶段产物（parse/extract/outline），请整体重跑")

    if report:
        report(10, f"重跑抽取模块 {module}")
    parsed = ParsedTender.model_validate(parse_json)
    llm = LLMClient(cfg, on_usage=UsageRecorder(tender_id))
    llm.stage = "extract"
    new = extract_all(
        parsed,
        llm,
        cfg,
        modules=(module,),
        progress=(lambda msg: report(40, msg)) if report else None,
    )

    # 以库里的台账为基线：artifacts 可能是 CLI 导入时留下的旧文件，缺段会在这里补回来
    merged = dict(extract_json)
    with SessionLocal() as session:
        merged["facts"] = [
            {
                "fact_key": row.fact_key,
                "value": row.value,
                "unit": row.unit,
                "page": row.page,
                "source_quote": row.source_quote,
                "state": row.state,
            }
            for row in session.scalars(
                select(TenderFact).where(TenderFact.tender_id == tender_id)
            )
        ]
        merged["scores"] = [
            {
                "seq": row.seq,
                "kind": row.kind or "score",
                "factor": row.factor,
                "standard": row.standard,
                "max_score": float(row.max_score) if row.max_score is not None else None,
                "page": row.page,
            }
            for row in session.scalars(
                select(ScoreItem).where(ScoreItem.tender_id == tender_id).order_by(ScoreItem.seq)
            )
        ]
        merged["rejects"] = [
            {
                "clause": row.clause,
                "stage": row.stage,
                "page": row.page,
                "source_quote": row.source_quote,
            }
            for row in session.scalars(
                select(RejectItem).where(RejectItem.tender_id == tender_id).order_by(RejectItem.id)
            )
        ]

    if module in ("basic", "qualification", "submission", "scoring"):
        facts = {f["fact_key"]: f for f in merged.get("facts", [])}
        for item in new.facts:
            facts[item.fact_key] = item.model_dump(mode="json")
        merged["facts"] = list(facts.values())
    if module == "scoring" and new.scores:
        merged["scores"] = [s.model_dump(mode="json") for s in new.scores]
    if module == "reject" and new.rejects:
        merged["rejects"] = [r.model_dump(mode="json") for r in new.rejects]
    if module == "format" and new.formats:
        merged["formats"] = [f.model_dump(mode="json") for f in new.formats]
    merged["warnings"] = [f"{module}: {w}" for w in new.warnings]
    _save(tender_id, "extract", merged)

    if report:
        report(75, "合并台账并重算检查")
    with SessionLocal() as session, session.begin():
        for model in (TenderFact, ScoreItem, RejectItem, Extraction):
            session.execute(delete(model).where(model.tender_id == tender_id))
        repo.store_extraction(session, tender_id, merged)
        gen = _gen_from_session(session, tender_id)
        _refresh_checks(session, tender_id, merged, outline_json, gen)

    return {
        "module": module,
        "facts": len(merged.get("facts") or []),
        "scores": len(merged.get("scores") or []),
        "rejects": len(merged.get("rejects") or []),
        "formats": len(merged.get("formats") or []),
        "warnings": new.warnings,
    }


def list_revisions(tender_id: UUID, section_id: int) -> list[dict]:
    with SessionLocal() as session:
        row = session.get(Section, section_id)
        if row is None or row.tender_id != tender_id:
            raise RuntimeError("章节不存在")
        rows = session.scalars(
            select(SectionRevision)
            .where(SectionRevision.section_id == section_id)
            .order_by(SectionRevision.id.desc())
        ).all()
        return [
            {
                "id": r.id,
                "version": r.version,
                "source": r.source,
                "word_count": r.word_count,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "blocks": r.blocks or [],
            }
            for r in rows
        ]


def restore_revision(tender_id: UUID, section_id: int, revision_id: int) -> dict:
    extract_json = read_artifact(tender_id, "extract")
    outline_json = read_artifact(tender_id, "outline")
    if not (extract_json and outline_json):
        raise RuntimeError("缺少阶段产物（extract/outline），请整体重跑")

    with SessionLocal() as session, session.begin():
        row = session.get(Section, section_id)
        if row is None or row.tender_id != tender_id:
            raise RuntimeError("章节不存在")
        revision = session.get(SectionRevision, revision_id)
        if revision is None or revision.section_id != section_id:
            raise RuntimeError("版本不存在")

        _snapshot(session, row, "restore")
        blocks = _clean_blocks(revision.blocks or [])
        body = blocks_to_text(blocks)
        row.blocks = blocks
        row.body = body
        row.word_count = len(body)
        row.blocking_issues = []
        row.version += 1
        session.flush()

        gen = _gen_from_session(session, tender_id)
        _save(tender_id, "gen", gen)
        _refresh_checks(session, tender_id, extract_json, outline_json, gen, content_changed=True)

        return {
            "id": row.id,
            "seq": row.seq,
            "title": row.title,
            "strategy": row.strategy,
            "word_count": row.word_count,
            "version": row.version,
        }


def regenerate_section(tender_id: UUID, section_id: int, cfg: Settings) -> dict:
    """只重写一章，然后全量重算检查结果。"""
    parse_json = read_artifact(tender_id, "parse")
    extract_json = read_artifact(tender_id, "extract")
    outline_json = read_artifact(tender_id, "outline")
    if not (parse_json and extract_json and outline_json):
        raise RuntimeError("缺少阶段产物（parse/extract/outline），请整体重跑")

    with SessionLocal() as session:
        row = session.get(Section, section_id)
        if row is None or row.tender_id != tender_id:
            raise RuntimeError("章节不存在")
        seq = row.seq

    outline_sections = [OutlineSection.model_validate(s) for s in outline_json["sections"]]
    target = next((s for s in outline_sections if s.seq == seq), None)
    if target is None:
        raise RuntimeError("大纲里找不到这一章，请整体重跑")

    llm = LLMClient(cfg, on_usage=UsageRecorder(tender_id))
    llm.stage = "generate"
    factor_of = _factor_of(extract_json)
    pages_map = {p["page_no"]: p for p in parse_json.get("pages", [])}
    tables: dict[int, dict] = {}
    for p in parse_json.get("pages", []):
        for t in p.get("tables", []):
            tables[t["index"]] = t
    target_factors = [factor_of[i] for i in target.score_item_ids if i in factor_of]
    material_block = ""
    citations: list[dict] = []
    if target.strategy == "llm":
        with SessionLocal() as session:
            query = knowledge.build_query(target.title, target_factors)
            material_block, citations = knowledge.search_for_generation(
                session, query, top_k=3, cfg=cfg
            )

    facts_view = {
        f["fact_key"]: FactView(
            key=f["fact_key"],
            value=f.get("value") or "",
            unit=f.get("unit"),
            state=f.get("state") or "ok",
            page=f.get("page"),
        )
        for f in extract_json.get("facts", [])
    }
    result = write_all(
        [target],
        facts_view,
        llm=llm,
        cfg=cfg,
        only={seq},
        factors_by_section={seq: target_factors},
        pages=pages_map,
        tables=tables,
        material_blocks={seq: material_block} if material_block else {},
        citations_by_section={seq: citations} if citations else {},
    )
    draft = result.sections[0]

    with SessionLocal() as session, session.begin():
        row = session.get(Section, section_id)
        if row is None:
            raise RuntimeError("章节不存在")
        _snapshot(session, row, "regenerate")
        row.body = draft.body
        row.blocks = draft.blocks
        row.word_count = draft.word_count
        row.blocking_issues = draft.warnings
        row.citations = draft.citations
        row.version += 1
        session.flush()

        gen = _gen_from_session(session, tender_id)
        _save(tender_id, "gen", gen)
        _refresh_checks(session, tender_id, extract_json, outline_json, gen, content_changed=True)

    return {
        "id": section_id,
        "seq": seq,
        "title": draft.title,
        "strategy": draft.strategy,
        "word_count": draft.word_count,
        "status": draft.status,
        "warnings": draft.warnings,
    }


def _clean_rewrite(text: str) -> str:
    clean = (text or "").strip()
    clean = re.sub(r"^```(?:text|markdown)?\s*|\s*```$", "", clean, flags=re.S).strip()
    clean = re.sub(r"^(?:改写后|改写结果|正文|新文)\s*[:：]\s*", "", clean)
    clean = re.sub(r"\n{3,}", "\n\n", clean)
    return clean.strip()


def rewrite_block(
    tender_id: UUID,
    payload: dict,
    cfg: Settings,
    report: Report = _noop,
) -> dict:
    """生成单段改写建议并落库，不直接改正文；用户预览确认后再 apply。"""
    started = time.time()
    report(5, "读取原段落")
    section_id = int(payload.get("section_id") or 0)
    block_index = int(payload.get("block_index") or 0)
    mode = str(payload.get("mode") or "expand")
    if mode not in REWRITE_MODES:
        raise RuntimeError(f"不支持的改写模式：{mode}")
    instruction = str(payload.get("instruction") or "").strip()[:500]
    use_materials = bool(payload.get("use_materials", True))
    target_raw = payload.get("target_words")

    extract_json = read_artifact(tender_id, "extract") or {}
    outline_json = read_artifact(tender_id, "outline") or {}
    with SessionLocal() as session:
        row = session.get(Section, section_id)
        if row is None or row.tender_id != tender_id:
            raise RuntimeError("章节不存在")
        blocks = row.blocks or []
        if block_index < 0 or block_index >= len(blocks):
            raise RuntimeError("段落位置已变化，请刷新章节后重试")
        block = blocks[block_index]
        if block.get("type") != "text":
            raise RuntimeError("目前只支持改写文本段落，表格请手工编辑")
        original = str(block.get("text") or "").strip()
        if not original:
            raise RuntimeError("这一段是空的，请先输入内容再改写")
        section_title = row.title
        section_version = row.version
        seq = row.seq
    if len(original) > 3000:
        raise RuntimeError("原段落过长（最多 3000 字）")

    try:
        target = int(target_raw) if target_raw not in (None, "") else None
    except (TypeError, ValueError) as exc:
        raise RuntimeError("目标字数不合法") from exc
    if target is None:
        if mode == "expand":
            target = max(len(original) * 2, len(original) + 120)
        elif mode == "shorten":
            target = max(40, int(len(original) * 0.6))
        else:
            target = len(original)
    target = max(40, min(int(target), 4000))

    factors: list[str] = []
    target_outline = next(
        (s for s in outline_json.get("sections", []) if s.get("seq") == seq), None
    )
    if target_outline:
        factor_of = _factor_of(extract_json)
        factors = [
            factor_of[i] for i in (target_outline.get("score_item_ids") or []) if i in factor_of
        ]

    report(25, "检索企业素材")
    material_block = ""
    citations: list[dict] = []
    if use_materials:
        with SessionLocal() as session:
            query = knowledge.build_query(section_title, factors, original[:800])
            material_block, citations = knowledge.search_for_generation(
                session, query, top_k=3, cfg=cfg
            )

    report(45, "调用模型改写")
    llm = LLMClient(cfg, on_usage=UsageRecorder(tender_id))
    llm.stage = "rewrite"
    if not llm.available:
        raise RuntimeError("LLM 未配置：请检查 .env 的 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL")
    system = REWRITE_PROMPT_PATH.read_text(encoding="utf-8")
    factor_text = "\n".join(f"- {x}" for x in factors) or "- （本章不对应具体评分项，按常规写法）"
    lower = max(40, int(target * 0.8))
    upper = max(lower, int(target * 1.2))
    user = (
        f"【字数硬约束】全文控制在 {lower}–{upper} 个汉字之间（目标约 {target} 字，按汉字个数统计，明显超出上限视为不合格）。\n\n"
        f"【章节标题】{section_title}\n\n"
        f"【评审/评分要求】\n{factor_text}\n\n"
        f"【改写模式】{REWRITE_MODES[mode]}（原文 {len(original)} 个汉字）\n"
        f"【补充要求】{instruction or '无'}\n\n"
        f"【原文段落】\n{original}"
    )
    if material_block:
        user = f"{user}\n\n{material_block}"
    user = f"{user}\n\n请直接输出改写后的正文，并确保汉字数不超过 {upper} 字。"
    try:
        raw = llm.call_text(
            system,
            user,
            max_tokens=min(6000, max(cfg.gen_max_tokens, int(target * 1.8) + 500)),
        )
    except LLMUnavailable as exc:
        raise RuntimeError(f"改写失败：{exc}") from exc
    proposed = _clean_rewrite(raw)
    if not proposed:
        raise RuntimeError("模型没有返回改写内容")

    report(85, "保存改写建议")
    elapsed_ms = int((time.time() - started) * 1000)
    with SessionLocal() as session, session.begin():
        suggestion = RewriteSuggestion(
            id=uuid4(),
            tender_id=tender_id,
            section_id=section_id,
            section_version=section_version,
            block_index=block_index,
            mode=mode,
            instruction=instruction,
            original_text=original,
            proposed_text=proposed,
            citations=citations,
            meta={
                "word_before": len(original),
                "word_after": len(proposed),
                "target_words": target,
                "use_materials": use_materials,
                "elapsed_ms": elapsed_ms,
            },
            status="pending",
        )
        session.add(suggestion)
        session.flush()
        rewrite_id = str(suggestion.id)
    return {
        "rewrite_id": rewrite_id,
        "section_id": section_id,
        "block_index": block_index,
        "mode": mode,
        "word_before": len(original),
        "word_after": len(proposed),
        "citations": citations,
    }


def apply_rewrite(tender_id: UUID, rewrite_id: UUID) -> dict:
    """应用改写建议：替换段落块（可扩成多段），走版本历史并重算检查。"""
    with SessionLocal() as session:
        suggestion = session.get(RewriteSuggestion, rewrite_id)
        if suggestion is None or suggestion.tender_id != tender_id:
            raise RuntimeError("改写建议不存在")
        if suggestion.status != "pending":
            raise RuntimeError("这条改写建议已处理")
        row = session.get(Section, suggestion.section_id)
        if row is None or row.tender_id != tender_id:
            raise RuntimeError("章节不存在")
        if row.version != suggestion.section_version:
            raise RuntimeError(
                f"这一章已被修改（当前 v{row.version}，建议基于 v{suggestion.section_version}），请重新生成改写"
            )
        blocks = copy.deepcopy(row.blocks or [])
        idx = suggestion.block_index
        if idx < 0 or idx >= len(blocks) or blocks[idx].get("type") != "text":
            raise RuntimeError("段落位置已变化，请重新生成改写")
        if str(blocks[idx].get("text") or "").strip() != suggestion.original_text.strip():
            raise RuntimeError("原段落内容已变化，请重新生成改写")
        paragraphs = [p.strip() for p in re.split(r"\n+", suggestion.proposed_text) if p.strip()]
        if not paragraphs:
            raise RuntimeError("改写结果为空")
        blocks[idx : idx + 1] = [{"type": "text", "text": p} for p in paragraphs]
        section_id = suggestion.section_id
        expected_version = suggestion.section_version
        citations = list(suggestion.citations or [])
    saved = update_section(
        tender_id,
        section_id,
        blocks,
        expected_version=expected_version,
        source="rewrite",
        citations=citations if citations else None,
    )
    with SessionLocal() as session, session.begin():
        suggestion = session.get(RewriteSuggestion, rewrite_id)
        if suggestion is not None:
            suggestion.status = "applied"
    return saved


def discard_rewrite(tender_id: UUID, rewrite_id: UUID) -> bool:
    with SessionLocal() as session, session.begin():
        suggestion = session.get(RewriteSuggestion, rewrite_id)
        if suggestion is None or suggestion.tender_id != tender_id:
            return False
        if suggestion.status == "pending":
            suggestion.status = "discarded"
        return True


def build_export_payload(tender_id: UUID) -> tuple[dict, dict[str, object]]:
    """从库里还原 export_docx 需要的 gen 结构、封面信息、盖章模板与素材。"""
    from app.config import get_settings

    with SessionLocal() as session:
        tender = session.get(Tender, tender_id)
        if tender is None:
            raise RuntimeError("招标文件记录不存在")
        facts = {
            f.fact_key: f.value
            for f in session.scalars(select(TenderFact).where(TenderFact.tender_id == tender_id))
        }
        from app.services.anonymity import resolve_mode as resolve_anonymity_mode

        bid_mode = resolve_anonymity_mode(session, tender)["effective"]
        meta_extra = dict(tender.meta or {})
        from app.services import bidder_profiles

        bidder = bidder_profiles.profile_for_tender(session, tender)
        profile: dict[str, str] = {}
        stamps: list[dict[str, object]] = []
        materials: dict[str, list] = {"performances": [], "personnel": []}
        if bidder is not None:
            profile = {key: str(getattr(bidder, key) or "") for key in fill.PROFILE_FIELDS}
            extra = bidder.extra or {}
            materials["performances"] = extra.get("performances") if isinstance(extra.get("performances"), list) else []
            materials["personnel"] = extra.get("personnel") if isinstance(extra.get("personnel"), list) else []
            stamp_dir = get_settings().bidder_stamp_dir
            for stamp in bidder.stamps or []:
                path = stamp_dir / str(stamp.get("file") or "")
                if not path.is_file():
                    continue
                stamps.append({**stamp, "path": str(path)})

    gen = load_gen(tender_id)
    meta: dict[str, object] = {
        "date": date.today().isoformat(),
        "bid_mode": bid_mode,
        "bidder": profile.get("company_name", "") if profile else "",
        "profile": profile,
        "stamps": stamps,
        "materials": materials,
        "quote": meta_extra.get("quote") or {},
        "fill_images_dir": str(get_settings().fill_image_dir / str(tender_id)),
    }
    for key in ("project_name", "project_code", "tenderer"):
        if facts.get(key):
            meta[key] = facts[key]
    return gen, meta


def export_tender(
    tender_id: UUID,
    out_path: Path,
    with_toc: bool = False,
    verify: bool = False,
    report: Callable[[int, str], None] | None = None,
    with_checklist: bool = True,
) -> Path:
    from app.export import export_docx
    from app.export.template_store import resolve_project_template

    def _report(pct: int, msg: str) -> None:
        if report:
            report(pct, msg)

    _report(5, "整理导出数据")
    gen, meta = build_export_payload(tender_id)
    with SessionLocal() as session:
        tender = session.get(Tender, tender_id)
        tpl = (
            resolve_project_template(session, tender)["path"]
            if tender is not None
            else None
        )
    out_path.parent.mkdir(parents=True, exist_ok=True)

    toc_pages = None
    if with_toc:
        from app.export.render import convert_to_pdf
        from app.export.soffice import locate_toc_pages

        _report(15, "生成目录草稿")
        with tempfile.TemporaryDirectory(prefix="zhibiao_toc_") as tmp:
            draft = Path(tmp) / (out_path.stem + "_draft.docx")
            export_docx(gen, meta, draft, None, template=tpl, include_pending=with_checklist)
            _report(35, "渲染 PDF 以计算目录页码")
            pdf = convert_to_pdf(draft, tmp)
            _report(65, "定位目录页码")
            toc_pages = locate_toc_pages(pdf, gen)
    _report(78 if with_toc else 30, "生成最终文档")
    final = export_docx(
        gen, meta, out_path, toc_pages, template=tpl, include_pending=with_checklist
    )
    _report(86, "更新目录域")
    from app.export.render import refresh_toc_fields

    refresh_toc_fields(final)

    if verify:
        _report(92, "核验导出文件")
        _record_export_check(tender_id, final)
    _report(96, "导出完成")
    return final


def export_out_path(tender_id: UUID) -> Path:
    """带时间戳的成品名：同一项目多次导出各留一份，避免后一次把前一次覆盖掉。"""
    from app.config import get_settings

    cfg = get_settings()
    cfg.ensure_dirs()
    return cfg.export_dir / f"{tender_id}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.docx"


def record_export(
    tender_id: UUID,
    out_path: Path,
    with_toc: bool = False,
    verify: bool = False,
    with_checklist: bool = True,
) -> dict:
    """登记最近一次导出的成品，供页面在任务完成后直接下载。

    导出改成后台任务后，成品落盘与任务完成是两个时刻：下载端点只认这份登记，
    不按文件名猜，避免路径穿越，也避免页面拿到半成品。

    每次导出各留一份文件，登记里同时维护最近 10 份的历史，更早的连同文件一起清掉。
    """
    from app.config import get_settings

    cfg = get_settings()
    with SessionLocal() as session, session.begin():
        tender = session.get(Tender, tender_id)
        if tender is None:
            raise RuntimeError("招标文件记录不存在")
        stem = Path(tender.filename).stem or "投标文件"
        info = {
            "at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "file": out_path.name,
            "filename": f"{stem}_投标文件.docx",
            "toc": with_toc,
            "verify": verify,
            "checklist": with_checklist,
            "size": out_path.stat().st_size if out_path.exists() else 0,
        }
        history = [
            h for h in ((tender.meta or {}).get("export_history") or []) if isinstance(h, dict)
        ]
        history = [h for h in history if h.get("file") != info["file"]]
        history.insert(0, info)
        kept, dropped = history[:EXPORT_HISTORY_KEEP], history[EXPORT_HISTORY_KEEP:]
        tender.meta = {**(tender.meta or {}), "last_export": info, "export_history": kept}

    kept_names = {str(h.get("file") or "") for h in kept}
    for item in dropped:
        _drop_export_file(cfg.export_dir, str(item.get("file") or ""))
    # 历史之外的同一项目成品（被挤出的、以及旧版无时间戳的）一并清掉，避免磁盘越攒越多。
    # 项目自查表固定是 {id}-check.docx，不属于导出历史，不能被这里的清理误删。
    check_report_name = f"{tender_id}-check.docx"
    for path in cfg.export_dir.glob(f"{tender_id}-*.docx"):
        if path.name not in kept_names and path.name != check_report_name:
            _drop_export_file(cfg.export_dir, path.name)
    if info["file"] != f"{tender_id}.docx":
        _drop_export_file(cfg.export_dir, f"{tender_id}.docx")
    return kept[0]


def _drop_export_file(export_dir: Path, name: str) -> None:
    if not name:
        return
    path = export_dir / name
    try:
        if path.exists() and path.resolve().parent == export_dir.resolve():
            path.unlink(missing_ok=True)
    except OSError:
        pass


def _apply_export_history(tender: Tender, history: list[dict]) -> bool:
    """把新的历史写回 meta；返回页码证据是否被清掉（调用方据此重算检查）。"""
    meta = dict(tender.meta or {})
    kept_files = {str(h.get("file") or "") for h in history}
    meta["export_history"] = history
    meta["last_export"] = history[0] if history else None
    check = meta.get("export_check") or {}
    cleared = bool(check.get("file")) and check["file"] not in kept_files
    if cleared:
        # 页码核对的对象已经不在了，留着会让 R19 拿不存在的成品说“通过”
        meta.pop("export_check", None)
    tender.meta = meta
    return cleared


def remove_export(tender_id: UUID, filename: str) -> dict:
    """删掉一份导出成品，只接受登记过的文件名；删最新一份时 last_export 顺位到下一份。"""
    from app.config import get_settings

    cfg = get_settings()
    with SessionLocal() as session, session.begin():
        tender = session.get(Tender, tender_id)
        if tender is None:
            raise RuntimeError("招标文件记录不存在")
        history = [h for h in ((tender.meta or {}).get("export_history") or []) if isinstance(h, dict)]
        index = next((i for i, h in enumerate(history) if h.get("file") == filename), None)
        if index is None:
            return {
                "removed": False,
                "count": len(history),
                "last_export": (tender.meta or {}).get("last_export"),
            }
        history.pop(index)
        cleared = _apply_export_history(tender, history)
        count = len(history)
        last = (tender.meta or {}).get("last_export")

    _drop_export_file(cfg.export_dir, filename)
    if cleared:
        _recompute_checks(tender_id)
    return {"removed": True, "count": count, "last_export": last}


def prune_export_history(tender_id: UUID, keep: int = 1) -> dict:
    """清掉旧成品，只留最近 keep 份（0 表示全清）。"""
    from app.config import get_settings

    cfg = get_settings()
    with SessionLocal() as session, session.begin():
        tender = session.get(Tender, tender_id)
        if tender is None:
            raise RuntimeError("招标文件记录不存在")
        history = [h for h in ((tender.meta or {}).get("export_history") or []) if isinstance(h, dict)]
        keep = max(0, keep)
        kept, dropped = history[:keep], history[keep:]
        cleared = _apply_export_history(tender, kept) if dropped else False
        last = (tender.meta or {}).get("last_export")

    for item in dropped:
        _drop_export_file(cfg.export_dir, str(item.get("file") or ""))
    if cleared:
        _recompute_checks(tender_id)
    return {"removed": len(dropped), "count": len(kept), "last_export": last}


def _recompute_checks(tender_id: UUID) -> None:
    """成品或页码证据变了之后，用已有产物重算 24 条检查。"""
    extract_json = read_artifact(tender_id, "extract")
    outline_json = read_artifact(tender_id, "outline")
    if not extract_json or not outline_json:
        return
    gen = load_gen(tender_id)
    with SessionLocal() as session, session.begin():
        _refresh_checks(session, tender_id, extract_json, outline_json, gen)


def _record_export_check(tender_id: UUID, docx_path: Path) -> dict:
    """把成品 docx 渲染成 PDF，扫页脚页码，结果写进 tender.meta 并重算检查。"""
    from app.export.render import convert_to_pdf
    from app.export.soffice import scan_footer_pages

    with tempfile.TemporaryDirectory(prefix="zhibiao_verify_") as tmp:
        pdf = convert_to_pdf(docx_path, tmp)
        result = scan_footer_pages(pdf)

    result["at"] = date.today().isoformat()
    result["file"] = docx_path.name
    with SessionLocal() as session, session.begin():
        tender = session.get(Tender, tender_id)
        if tender is None:
            raise RuntimeError("招标文件记录不存在")
        tender.meta = {**(tender.meta or {}), "export_check": result}

    _recompute_checks(tender_id)
    return result


def mark_export_evidence_stale(tender_id: UUID, reason: str) -> bool:
    """页边距、模板这类会改变分页的改动发生后，旧页码证据不再代表当前成品。"""
    with SessionLocal() as session, session.begin():
        tender = session.get(Tender, tender_id)
        if tender is None:
            raise RuntimeError("招标文件记录不存在")
        info = (tender.meta or {}).get("export_check") or {}
        if not info.get("at") and not info.get("stale"):
            return False
        # 已经 stale 也要更新原因：先后改过正文和模板时，页面应当说的是最近一次原因
        previous = info.get("previous_at") or info.get("at")
        tender.meta = {
            **(tender.meta or {}),
            "export_check": {"stale": True, "previous_at": previous, "stale_reason": reason},
        }

    _recompute_checks(tender_id)
    return True

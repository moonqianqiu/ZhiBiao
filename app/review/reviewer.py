"""独立审查子 Agent：与写作分开上下文，对成稿做补充审查。

约束：
- 只给建议，不直接改正文；
- 不占 24 条确定性规则编号；
- 输出严格清洗后的结构化 findings，存到 tender.meta["ai_review"]；
- 正文修改后由 pipeline._refresh_checks 标记 stale，由用户手动重新审查。
"""

from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.config import PROJECT_ROOT, Settings
from app.core.db import SessionLocal
from app.core.models import Section, Tender
from app.llm.client import LLMClient, LLMTruncated, LLMUnavailable
from app.services.usage import UsageRecorder

log = logging.getLogger("zhibiao.review")

PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "review.md"
LOCAL_TZ = ZoneInfo("Asia/Shanghai")
SEVERITIES = ("high", "medium", "low")
CATEGORIES = ("响应深度", "逻辑结构", "前后一致", "空泛套话", "台账一致性", "其他")
FACT_LABELS = {
    "project_name": "项目名称",
    "project_code": "项目编号",
    "tenderer": "招标人",
    "agency": "代理机构",
    "budget": "预算金额",
    "price_cap": "最高投标限价",
    "duration": "工期/服务期",
    "bid_validity": "投标有效期",
    "scope": "招标范围",
    "site": "建设地点",
    "quality_standard": "质量/验收标准",
    "deadline": "投标截止时间",
    "opening_time": "开标时间",
}

Report = Callable[[int, str], None]


def _noop(_pct: int, _msg: str) -> None:
    return None


def _read_artifact(tender_id: UUID, name: str) -> dict[str, Any] | None:
    path = PROJECT_ROOT / "data" / "artifacts" / str(tender_id) / f"{name}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _now_label() -> str:
    return datetime.now(LOCAL_TZ).strftime("%Y-%m-%d %H:%M")


def _context_block(extract: dict[str, Any], outline: dict[str, Any]) -> str:
    facts = extract.get("facts") or []
    fact_lines = []
    for f in facts:
        if not isinstance(f, dict) or f.get("state", "ok") != "ok":
            continue
        value = str(f.get("value") or "").strip()
        if not value:
            continue
        unit = str(f.get("unit") or "").strip()
        label = FACT_LABELS.get(str(f.get("fact_key") or ""), str(f.get("fact_key") or ""))
        fact_lines.append(f"- {label}：{value}{(' ' + unit) if unit and unit not in value else ''}")

    factors = {int(s["seq"]): s for s in extract.get("scores", []) if isinstance(s, dict) and s.get("seq")}
    score_lines = []
    for seq, s in sorted(factors.items()):
        if s.get("kind") == "veto":
            continue
        score = s.get("max_score")
        score_txt = f"（{score} 分）" if score is not None else ""
        score_lines.append(f"- #{seq} {s.get('factor') or ''}{score_txt}：{s.get('standard') or ''}".strip())

    mapping_lines = []
    for sec in outline.get("sections") or []:
        if not isinstance(sec, dict):
            continue
        ids = [int(i) for i in (sec.get("score_item_ids") or []) if str(i).isdigit()]
        if ids:
            names = [str(factors[i].get("factor") or f"评分项{i}") for i in ids if i in factors]
            mapping_lines.append(f"- 第 {sec.get('seq')} 章《{sec.get('title')}》→ {'；'.join(names)}")

    parts = ["【项目台账】", "\n".join(fact_lines) or "- （无）"]
    parts += ["", "【评分项】", "\n".join(score_lines) or "- （无）"]
    if mapping_lines:
        parts += ["", "【章节与评分项映射】", "\n".join(mapping_lines)]
    return "\n".join(parts)


def build_section_blocks(
    rows: list[Section],
    extract: dict[str, Any],
    outline: dict[str, Any],
) -> list[tuple[int, str]]:
    """把成稿章节拼成待审查文本块，返回 [(seq, text)]，保持章节顺序。"""
    factors = {int(s["seq"]): s for s in extract.get("scores", []) if isinstance(s, dict) and s.get("seq")}
    outline_by_seq = {
        int(s["seq"]): s for s in outline.get("sections") or [] if isinstance(s, dict) and s.get("seq")
    }
    blocks: list[tuple[int, str]] = []
    for row in sorted(rows, key=lambda r: r.seq):
        meta = outline_by_seq.get(row.seq, {})
        ids = [int(i) for i in (meta.get("score_item_ids") or []) if str(i).isdigit()]
        names = [str(factors[i].get("factor") or f"评分项{i}") for i in ids if i in factors]
        heading = f"### 第 {row.seq} 章：{row.title}"
        if names:
            heading += f"（对应评分项：{'；'.join(names)}）"
        body = (row.body or "").strip() or "（本章没有正文）"
        blocks.append((row.seq, f"{heading}\n{body}"))
    return blocks


def make_batches(blocks: list[tuple[int, str]], max_chars: int) -> list[list[tuple[int, str]]]:
    """按字符预算把章节分组成若干批，避免一次请求过长。"""
    batches: list[list[tuple[int, str]]] = []
    current: list[tuple[int, str]] = []
    used = 0
    limit = max(100, int(max_chars))
    for seq, text in blocks:
        clipped = text[:limit]
        if len(text) > limit:
            clipped += "\n…（本章过长，已截断）"
        if current and used + len(clipped) > limit:
            batches.append(current)
            current = []
            used = 0
        current.append((seq, clipped))
        used += len(clipped)
    if current:
        batches.append(current)
    return batches


def _clean_text(value: Any, limit: int) -> str:
    text = " ".join(str(value or "").split())
    return text[:limit]


def normalize_findings(
    raw: dict[str, Any] | list[Any],
    sections: dict[int, str],
    *,
    max_findings: int,
) -> list[dict[str, Any]]:
    """把模型输出清洗成固定结构：丢弃无依据/不合法的条目并去重。"""
    items = raw.get("findings") if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        return []
    out: list[dict[str, Any]] = []
    seen: set[tuple[int, str, str]] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        issue = _clean_text(item.get("issue"), 400)
        if not issue:
            continue
        suggestion_seed = _clean_text(item.get("suggestion"), 400)
        # 模型偶尔把“核对后与资料一致，无问题”的正面确认也写进 findings，直接丢弃。
        _positive = issue + suggestion_seed
        if re.search(
            r"(无问题|与(?:资料|台账|招标文件|原文)[^。；\n]{0,12}一致|无需修改|无需整改|无需调整)",
            _positive,
        ) and not re.search(
            r"(不一致|不符|缺少|缺失|未提供|未附|未记载|未列|编造|张冠李戴|矛盾|错误|风险|应改为|需补充|建议删除|建议补充|未落实|残留|占位)",
            _positive,
        ):
            continue
        quote = _clean_text(item.get("quote"), 120)
        seq_raw = item.get("section_seq", item.get("seq"))
        try:
            seq = int(seq_raw)
        except (TypeError, ValueError):
            seq = 0
        if seq not in sections:
            # 模型给错序号时，尝试用原文摘录定位章节；定位不到就丢弃
            seq = next((k for k, body in sections.items() if quote and quote[:30] in body), 0)
        if seq not in sections:
            continue
        squashed_quote = "".join(quote.split())
        if not squashed_quote or squashed_quote not in "".join(sections[seq].split()):
            # 引文必须逐字来自成稿；模型凭记忆引用已被修复删掉的旧句子时直接丢弃
            seq = next(
                (k for k, body in sections.items() if squashed_quote and squashed_quote in "".join(body.split())),
                0,
            )
            if seq not in sections:
                continue
        severity = str(item.get("severity") or "").strip().lower()
        severity = {"高": "high", "中": "medium", "低": "low"}.get(severity, severity)
        if severity not in SEVERITIES:
            severity = "medium"
        category = str(item.get("category") or "").strip()
        if category not in CATEGORIES:
            category = "其他"
        suggestion = _clean_text(item.get("suggestion"), 400) or "建议人工复核该段并补充针对性内容。"
        key = (seq, quote[:40], issue[:40])
        if key in seen:
            continue
        seen.add(key)
        out.append(
            {
                "severity": severity,
                "category": category,
                "section_seq": seq,
                "quote": quote,
                "issue": issue,
                "suggestion": suggestion,
            }
        )
        if len(out) >= max_findings:
            break
    return out


def _severity_rank(item: dict[str, Any]) -> int:
    return {"high": 0, "medium": 1, "low": 2}.get(str(item.get("severity")), 3)


def run_review(tender_id: UUID, cfg: Settings, report: Report = _noop) -> dict[str, Any]:
    """独立审查成稿：分批调用独立上下文的模型，结果写入 tender.meta["ai_review"]。"""
    extract = _read_artifact(tender_id, "extract")
    outline = _read_artifact(tender_id, "outline")
    if not extract or not outline:
        raise RuntimeError("缺少抽取或大纲产物，请先完成整本生成")

    with SessionLocal() as session:
        tender = session.get(Tender, tender_id)
        if tender is None:
            raise RuntimeError("招标文件记录不存在")
        rows = list(
            session.scalars(select(Section).where(Section.tender_id == tender_id).order_by(Section.seq))
        )
    if not rows:
        raise RuntimeError("还没有正文，先生成标书再审查")

    report(8, "整理审查材料")
    section_blocks = build_section_blocks(rows, extract, outline)
    review_cfg = cfg
    if cfg.review_model.strip():
        review_cfg = cfg.model_copy(update={"llm_model": cfg.review_model.strip()})
    llm = LLMClient(review_cfg, on_usage=UsageRecorder(tender_id))
    llm.stage = "review"
    if not llm.available:
        raise RuntimeError("LLM 未配置：请检查 .env 的 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL")

    system = PROMPT_PATH.read_text(encoding="utf-8")
    context = _context_block(extract, outline)
    batches = make_batches(section_blocks, cfg.review_batch_chars)
    per_batch = max(1, cfg.review_max_findings_per_batch)
    total_limit = max(1, cfg.review_max_findings_total)
    bodies = {row.seq: (row.body or "") for row in rows}
    findings: list[dict[str, Any]] = []
    seen_global: set[tuple[int, str, str]] = set()
    started = time.time()

    for idx, batch in enumerate(batches, start=1):
        report(12 + int(72 * (idx - 1) / len(batches)), f"独立复核：第 {idx}/{len(batches)} 批章节")
        chapter_text = "\n\n".join(text for _seq, text in batch)
        batch_limit = per_batch
        user = (
            f"{context}\n\n"
            f"【待审查成稿（第 {idx}/{len(batches)} 批）】\n{chapter_text}\n\n"
            f"这一批最多输出 {batch_limit} 条 findings，按严重度从高到低。"
        )
        try:
            try:
                raw = llm.call_json(system, user, max_tokens=cfg.review_max_tokens)
            except LLMTruncated:
                if batch_limit <= 2:
                    raise
                batch_limit = max(1, batch_limit // 2)
                user = user.replace(f"最多输出 {per_batch} 条", f"最多输出 {batch_limit} 条")
                raw = llm.call_json(system, user, max_tokens=cfg.review_max_tokens)
        except LLMUnavailable as exc:
            raise RuntimeError(f"独立审查调用失败：{exc}") from exc
        cleaned = normalize_findings(raw, bodies, max_findings=batch_limit)
        for item in cleaned:
            key = (item["section_seq"], item["quote"][:40], item["issue"][:40])
            if key in seen_global:
                continue
            seen_global.add(key)
            findings.append(item)
            if len(findings) >= total_limit:
                break
        if len(findings) >= total_limit:
            break

    findings.sort(key=lambda x: (_severity_rank(x), x["section_seq"]))
    stats = {
        "total": len(findings),
        "high": sum(1 for f in findings if f["severity"] == "high"),
        "medium": sum(1 for f in findings if f["severity"] == "medium"),
        "low": sum(1 for f in findings if f["severity"] == "low"),
        "sections": len(section_blocks),
        "batches": len(batches),
        "chars": sum(len(body) for body in bodies.values()),
    }
    result = {
        "at": _now_label(),
        "model": review_cfg.llm_model,
        "stale": False,
        "stale_reason": None,
        "stats": stats,
        "findings": findings,
        "elapsed_ms": int((time.time() - started) * 1000),
    }
    report(92, "保存审查结果")
    with SessionLocal() as session, session.begin():
        tender = session.get(Tender, tender_id)
        if tender is None:
            raise RuntimeError("招标文件记录不存在")
        tender.meta = {**(tender.meta or {}), "ai_review": result}

    out_dir = PROJECT_ROOT / "data" / "artifacts" / str(tender_id)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "review.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result
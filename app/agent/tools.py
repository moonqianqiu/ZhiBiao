"""子 Agent 有界只读工具：让修复/审查子 Agent 能主动核对台账、投标人资料与其他章节。

设计约束：
- 只读，不写库、不改正文，所有调用由主流程记录并受步数上限约束；
- 结果统一裁剪为 JSON 文本，避免把整份标书塞回 Prompt；
- 与具体 LLM 协议无关：模型输出 {"tool_calls":[{"name":...,"args":{...}}]} 即可触发。
"""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select

from app.core.db import SessionLocal
from app.core.models import BidderProfile, Issue, Section, TenderFact

MAX_RESULT_CHARS = 2600

TOOL_GUIDE = """【可调用工具（只读，有步数上限）】
如现有上下文不足以判断或修复，可先只输出下面格式调用工具，拿到结果后继续；确认足够后直接输出最终 JSON：
{"tool_calls":[{"name":"工具名","args":{...}}]}
可用工具：
- search_facts {"query":"关键词"}：检索招标台账字段（项目名称、工期、服务期、金额、资质要求等）
- search_sections {"query":"关键词"}：检索其他章节正文，返回章节序号、标题与命中片段
- read_section {"seq":章节序号}：读取指定章节正文（最多 3000 字）
- get_bidder_profile {}：读取投标人资料（公司名称、经营范围、资质、业绩、人员等）
- list_rule_issues {"rule_id":"可选"}：查看当前规则检查的必须修问题
工具调用不超过 {steps} 步；工具只读，不能修改正文。"""


def extract_tool_calls(data: dict[str, Any]) -> list[dict[str, Any]]:
    """兼容单工具与多工具两种返回形态。"""
    calls: list[dict[str, Any]] = []
    raw_list = data.get("tool_calls")
    if isinstance(raw_list, list):
        calls.extend(x for x in raw_list if isinstance(x, dict))
    single = data.get("tool")
    if isinstance(single, dict):
        calls.append(single)
    elif isinstance(data.get("tool_name"), str):
        calls.append({"name": data.get("tool_name"), "args": data.get("tool_args") or {}})
    out: list[dict[str, Any]] = []
    for item in calls:
        name = str(item.get("name") or item.get("tool") or "").strip()
        args = item.get("args") or item.get("arguments") or {}
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except json.JSONDecodeError:
                args = {"query": args}
        if not name:
            continue
        out.append({"name": name, "args": args if isinstance(args, dict) else {}})
    return out


def _clip(text: str) -> str:
    if len(text) <= MAX_RESULT_CHARS:
        return text
    return text[:MAX_RESULT_CHARS] + "…（已截断）"


def _search_facts(tender_id: UUID, query: str) -> list[dict[str, Any]]:
    q = (query or "").strip()
    with SessionLocal() as session:
        stmt = select(TenderFact).where(TenderFact.tender_id == tender_id)
        if q:
            like = f"%{q}%"
            stmt = stmt.where(or_(TenderFact.fact_key.ilike(like), TenderFact.value.ilike(like)))
        rows = list(session.scalars(stmt.limit(12)))
        out = []
        for row in rows:
            value = str(row.value or "").strip()
            unit = str(row.unit or "").strip()
            if unit and unit not in value:
                value = f"{value} {unit}"
            out.append({"fact_key": row.fact_key, "value": value[:180], "page": getattr(row, "page", None)})
        return out


def _search_sections(tender_id: UUID, query: str, current_seq: int | None = None) -> list[dict[str, Any]]:
    q = (query or "").strip()
    with SessionLocal() as session:
        rows = list(
            session.scalars(
                select(Section).where(Section.tender_id == tender_id).order_by(Section.seq).limit(120)
            )
        )
    hits: list[dict[str, Any]] = []
    for row in rows:
        if current_seq is not None and row.seq == current_seq:
            continue
        body = row.body or ""
        if q and q not in (row.title or "") and q not in body:
            continue
        idx = body.find(q) if q else -1
        if idx >= 0:
            start = max(0, idx - 70)
            snippet = body[start : idx + 150].replace("\n", " ")
        else:
            snippet = body[:180].replace("\n", " ")
        hits.append({"seq": row.seq, "title": row.title, "strategy": row.strategy, "snippet": snippet})
        if len(hits) >= 8:
            break
    return hits


def _read_section(tender_id: UUID, seq: int) -> dict[str, Any] | None:
    with SessionLocal() as session:
        row = session.scalar(select(Section).where(Section.tender_id == tender_id, Section.seq == seq))
        if row is None:
            return None
        body = (row.body or "").strip()
        return {"seq": row.seq, "title": row.title, "strategy": row.strategy, "body": body[:3000]}


def _bidder_profile(tender_id: UUID) -> dict[str, Any]:
    with SessionLocal() as session:
        from app.services import bidder_profiles

        bidder = bidder_profiles.profile_for_tender(session, tender_id)
        if bidder is None:
            return {}
        fields = (
            "company_name", "credit_code", "legal_rep", "authorized_rep", "registered_capital",
            "established_at", "address", "phone", "email", "business_scope", "qualification",
            "extra",
        )
        out: dict[str, Any] = {}
        for key in fields:
            value = getattr(bidder, key, None)
            if value is None or value == "" or value == []:
                continue
            text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
            out[key] = text[:700]
        return out


def _list_rule_issues(tender_id: UUID, rule_id: str) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        stmt = select(Issue).where(Issue.tender_id == tender_id, Issue.state == "must_fix")
        if rule_id:
            stmt = stmt.where(Issue.rule_id == rule_id.upper())
        rows = list(session.scalars(stmt.order_by(Issue.rule_id).limit(15)))
        return [
            {
                "rule_id": row.rule_id,
                "message": (row.message or "")[:220],
                "suggestion": (row.suggestion or "")[:220],
            }
            for row in rows
        ]


def execute_tool_call(tender_id: UUID, call: dict[str, Any], current_seq: int | None = None) -> dict[str, Any]:
    name = str(call.get("name") or "").strip()
    args = call.get("args") if isinstance(call.get("args"), dict) else {}
    try:
        if name == "search_facts":
            result: Any = _search_facts(tender_id, str(args.get("query") or ""))
        elif name == "search_sections":
            result = _search_sections(tender_id, str(args.get("query") or ""), current_seq=current_seq)
        elif name == "read_section":
            seq = int(args.get("seq") or 0)
            result = _read_section(tender_id, seq) or {"error": f"未找到第 {seq} 章"}
        elif name == "get_bidder_profile":
            result = _bidder_profile(tender_id)
        elif name == "list_rule_issues":
            result = _list_rule_issues(tender_id, str(args.get("rule_id") or ""))
        else:
            result = {"error": f"未知工具 {name}，可用：search_facts / search_sections / read_section / get_bidder_profile / list_rule_issues"}
    except Exception as exc:  # noqa: BLE001 - 工具异常回传给模型，不中断流程
        result = {"error": f"工具执行失败：{type(exc).__name__}: {exc}"}
    text = json.dumps(result, ensure_ascii=False)
    return {"name": name, "args": args, "ok": "error" not in (result if isinstance(result, dict) else {}), "result": _clip(text)}


def execute_tool_calls(
    tender_id: UUID, calls: list[dict[str, Any]], current_seq: int | None = None
) -> tuple[str, list[dict[str, Any]]]:
    records = [execute_tool_call(tender_id, call, current_seq=current_seq) for call in calls]
    observation = json.dumps(
        [{"tool": r["name"], "args": r["args"], "result": r["result"]} for r in records],
        ensure_ascii=False,
        indent=2,
    )
    return observation, records
"""上下文工程：按任务组装 ContextPack、预算裁剪、工作记忆与历史检索。"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.models import AgentMemoryEntry, BidderProfile, WorkflowRun
from app.generation.commitments import (
    commitment_checklist,
    extract_fact_values,
    is_commitment_carrier,
)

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

BIDDER_FIELDS = (
    ("company_name", "公司名称"),
    ("credit_code", "统一社会信用代码"),
    ("legal_rep", "法定代表人"),
    ("address", "注册地址"),
    ("office_address", "办公地址"),
    ("company_type", "企业类型"),
    ("registered_capital", "注册资本"),
    ("established_at", "成立日期"),
    ("business_scope", "经营范围"),
    ("small_enterprise_type", "中小企业类型"),
    ("qualification", "资质名称/等级"),
    ("qualification_no", "资质证书编号"),
    ("qualification_expiry", "资质有效期"),
    ("safety_cert_no", "安全生产许可证编号"),
    ("safety_cert_expiry", "安全生产许可证有效期"),
    ("iso_cert", "体系认证"),
    ("authorized_rep", "授权代表"),
    ("contact_person", "联系人"),
    ("phone", "联系电话"),
    ("email", "电子邮箱"),
    ("employees", "从业人数"),
    ("annual_revenue", "上年度营业收入"),
    ("total_assets", "上年度资产总额"),
    ("industry", "所属行业"),
    ("product_name", "产品名称"),
    ("manufacturer", "制造商"),
    ("factory_address", "生产地址"),
    ("key_component", "关键组件"),
    ("key_process", "关键工序"),
    ("component_cost_ratio", "组件成本占比"),
    ("product_cost_ratio", "产品成本占比"),
    ("disabled_welfare_unit", "残疾人福利性单位"),
    ("bank_name", "开户银行"),
    ("bank_account", "银行账号"),
    ("bank_branch_no", "开户行联行号"),
    ("postal_code", "邮政编码"),
    ("office_postal_code", "办公地址邮编"),
    ("company_name_en", "英文名称"),
    ("business_term", "营业期限"),
    ("registration_authority", "登记机关"),
    ("company_website", "公司官网"),
    ("fax", "传真"),
    ("bidder_role", "投标人角色"),
    ("legal_rep_phone", "法定代表人电话"),
    ("qualification_authority", "资质发证机关"),
    ("qualification_issue_date", "资质发证日期"),
    ("iso_cert_no", "体系认证证书编号"),
    ("iso_cert_expiry", "体系认证有效期"),
    ("credit_rating", "信用等级"),
    ("tax_credit_level", "纳税信用等级"),
    ("social_insurance_count", "社保参保人数"),
    ("no_major_violation", "无重大违法记录"),
    ("bank_address", "开户行地址"),
    ("basic_account_license_no", "基本户开户许可证编号"),
    ("authorized_rep_title", "授权代表职务"),
    ("authorized_rep_phone", "授权代表电话"),
    ("authorization_valid_until", "授权委托书有效期"),
    ("contact_department", "联系人部门"),
    ("contact_title", "联系人职务"),
    ("audit_report_note", "审计报告情况"),
    ("debt_ratio", "资产负债率"),
    ("bank_credit_line", "银行授信额度"),
    ("credit_proof_note", "资信证明情况"),
    ("product_brand", "产品品牌"),
    ("product_model", "规格型号"),
    ("product_origin", "产地"),
    ("executive_standard", "执行标准"),
    ("production_license_no", "生产许可证编号"),
    ("inspection_report_no", "检测报告编号"),
    ("warranty_period", "质保期"),
    ("supply_cycle", "供货周期"),
    ("capacity_note", "产能 / 库存说明"),
    ("local_service_address", "本地服务网点地址"),
    ("local_service_phone", "本地服务网点电话"),
    ("after_sales_count", "售后人员数量"),
)

CATEGORIES = ("响应深度", "逻辑结构", "前后一致", "空泛套话", "台账一致性", "其他")


def estimate_tokens(text_value: str) -> int:
    """保守估算：中文约 0.8 token/字 + 固定开销。"""
    return max(1, int(len(text_value or "") * 0.8) + 20)


def trim_to_tokens(value: str, max_tokens: int) -> tuple[str, bool]:
    limit = max(40, int(max_tokens / 0.8))
    if len(value) <= limit:
        return value, False
    return value[:limit].rstrip() + "\n…（已按上下文预算截断）", True


def facts_block(extract: dict[str, Any]) -> str:
    lines = []
    for f in extract.get("facts") or []:
        if not isinstance(f, dict) or f.get("state", "ok") != "ok":
            continue
        value = str(f.get("value") or "").strip()
        if not value:
            continue
        label = FACT_LABELS.get(str(f.get("fact_key") or ""), str(f.get("fact_key") or ""))
        unit = str(f.get("unit") or "").strip()
        page = f.get("page")
        suffix = f"（见第 {page} 页）" if page else ""
        lines.append(f"- {label}：{value}{(' ' + unit) if unit and unit not in value else ''}{suffix}")
    return "\n".join(lines) or "- （台账信息缺失）"


def score_items(extract: dict[str, Any], outline: dict[str, Any], seq: int) -> list[dict[str, Any]]:
    by_seq = {
        int(s["seq"]): s
        for s in extract.get("scores") or []
        if isinstance(s, dict) and s.get("seq") is not None
    }
    outline_sec = next(
        (s for s in outline.get("sections") or [] if isinstance(s, dict) and int(s.get("seq") or 0) == seq),
        {},
    )
    ids = [int(i) for i in outline_sec.get("score_item_ids") or [] if str(i).isdigit()]
    out: list[dict[str, Any]] = []
    for i in ids:
        item = by_seq.get(i)
        if not item:
            continue
        out.append(
            {
                "seq": i,
                "kind": item.get("kind") or "score",
                "factor": item.get("factor") or "",
                "standard": item.get("standard") or "",
                "max_score": item.get("max_score"),
                "page": item.get("page"),
            }
        )
    return out


def all_score_block(extract: dict[str, Any]) -> str:
    lines = []
    for s in extract.get("scores") or []:
        if not isinstance(s, dict):
            continue
        if (s.get("kind") or "score") != "score":
            continue
        score = s.get("max_score")
        score_txt = f"（{score} 分）" if score is not None else ""
        lines.append(
            f"- #{s.get('seq')} {s.get('factor') or ''}{score_txt}：{s.get('standard') or ''}".strip()
        )
    return "\n".join(lines) or "- （无评分项）"


def section_score_block(extract: dict[str, Any], outline: dict[str, Any], seq: int) -> str:
    items = score_items(extract, outline, seq)
    if not items:
        return "- 本章未直接映射评分项，按招标文件通用要求与项目台账写作。"
    lines = []
    for it in items:
        score = it["max_score"]
        score_txt = f"（{score} 分）" if score is not None else ""
        page = f"，第 {it['page']} 页" if it.get("page") else ""
        lines.append(
            f"- 评分项 #{it['seq']} {it['factor']}{score_txt}{page}\n  评分标准：{it['standard'] or '（未抽取到标准原文）'}"
        )
    return "\n".join(lines)


def veto_block(extract: dict[str, Any]) -> str:
    lines: list[str] = []
    seen: set[str] = set()
    for s in extract.get("scores") or []:
        if not isinstance(s, dict) or (s.get("kind") or "score") != "veto":
            continue
        body = (s.get("standard") or s.get("factor") or "").strip()
        if body and body not in seen:
            seen.add(body)
            page = f"（第 {s.get('page')} 页）" if s.get("page") else ""
            lines.append(f"- {body}{page}")
    for r in extract.get("rejects") or []:
        if not isinstance(r, dict):
            continue
        clause = str(r.get("clause") or "").strip()
        if clause and clause not in seen:
            seen.add(clause)
            page = f"（第 {r.get('page')} 页）" if r.get("page") else ""
            stage = "开标" if r.get("stage") == "opening" else "评审"
            lines.append(f"- [{stage}否决] {clause}{page}")
    return "\n".join(lines) or "- （未抽取到否决条款）"


def bidder_block(bidder: BidderProfile | None) -> str:
    if bidder is None:
        return "- （未维护投标人资料）"
    lines = []
    for attr, label in BIDDER_FIELDS:
        value = str(getattr(bidder, attr, "") or "").strip()
        if value:
            lines.append(f"- {label}：{value}")
    extra = bidder.extra or {}
    perf = extra.get("performances") if isinstance(extra.get("performances"), list) else []
    people = extra.get("personnel") if isinstance(extra.get("personnel"), list) else []
    products = extra.get("products") if isinstance(extra.get("products"), list) else []
    if perf:
        lines.append(f"- 类似项目业绩（共 {len(perf)} 项，正文只能引用以下内容）：")
        for index, item in enumerate(perf, start=1):
            if not isinstance(item, dict):
                continue
            parts = [
                str(item.get(key) or "").strip()
                for key in ("name", "amount", "completed_at", "proof")
            ]
            name, amount, completed_at, proof = (*parts, "")[:4]
            desc = "；".join(
                x
                for x in (
                    f"项目名称：{name}" if name else "",
                    f"采购人：{item.get('purchaser') or ''}".strip("：") if str(item.get("purchaser") or "").strip() else "",
                    f"合同编号：{item.get('contract_no') or ''}".strip("：") if str(item.get("contract_no") or "").strip() else "",
                    f"合同金额：{amount}" if amount else "",
                    f"签订时间：{item.get('signed_at') or ''}".strip("：") if str(item.get("signed_at") or "").strip() else "",
                    f"完成时间：{completed_at}" if completed_at else "",
                    f"验收时间：{item.get('acceptance_at') or ''}".strip("：") if str(item.get("acceptance_at") or "").strip() else "",
                    f"标的/服务内容：{item.get('subject') or ''}".strip("：") if str(item.get("subject") or "").strip() else "",
                    f"是否类似业绩：{item.get('is_similar') or ''}".strip("：") if str(item.get("is_similar") or "").strip() else "",
                    f"证明材料：{proof}" if proof else "",
                    f"联系人及电话：{item.get('contact') or ''}".strip("：") if str(item.get("contact") or "").strip() else "",
                )
                if x
            )
            if desc:
                lines.append(f"  {index}. {desc}")
    if people:
        lines.append(f"- 拟投入人员（共 {len(people)} 名，正文只能引用以下内容）：")
        for index, item in enumerate(people, start=1):
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            role = str(item.get("role") or "").strip()
            cert_no = str(item.get("cert_no") or "").strip()
            cert_expiry = str(item.get("cert_expiry") or "").strip()
            desc = "；".join(
                x
                for x in (
                    f"姓名：{name}" if name else "",
                    f"拟任岗位：{role}" if role else "",
                    f"证书名称：{item.get('cert_name') or ''}".strip("：") if str(item.get("cert_name") or "").strip() else "",
                    f"证书编号：{cert_no}" if cert_no else "",
                    f"证书有效期：{cert_expiry}" if cert_expiry else "",
                    f"专业：{item.get('major') or ''}".strip("：") if str(item.get("major") or "").strip() else "",
                    f"职称：{item.get('title') or ''}".strip("：") if str(item.get("title") or "").strip() else "",
                    f"学历：{item.get('education') or ''}".strip("：") if str(item.get("education") or "").strip() else "",
                    f"工作年限：{item.get('work_years') or ''}".strip("：") if str(item.get("work_years") or "").strip() else "",
                    f"社保缴纳月数：{item.get('social_security_months') or ''}".strip("：") if str(item.get("social_security_months") or "").strip() else "",
                    f"联系电话：{item.get('phone') or ''}".strip("：") if str(item.get("phone") or "").strip() else "",
                )
                if x
            )
            if desc:
                lines.append(f"  {index}. {desc}")
    if products:
        lines.append("- 产品 / 服务信息：")
        for index, item in enumerate(products, start=1):
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            manufacturer = str(item.get("manufacturer") or "").strip()
            factory = str(item.get("factory_address") or "").strip()
            desc = "；".join(
                x
                for x in (
                    f"名称：{name}" if name else "",
                    f"制造商：{manufacturer}" if manufacturer else "",
                    f"生产地址：{factory}" if factory else "",
                )
                if x
            )
            if desc:
                lines.append(f"  {index}. {desc}")
    return "\n".join(lines) or "- （投标人资料为空）"


def decision_block(decisions: list[dict[str, Any]] | None, conflicts: list[dict[str, Any]] | None = None) -> str:
    lines = []
    for d in decisions or []:
        if not isinstance(d, dict):
            continue
        lines.append(f"- 已确认口径：{d.get('topic') or d.get('label') or '事项'} = {d.get('value') or ''}")
    for c in conflicts or []:
        if not isinstance(c, dict):
            continue
        lines.append(
            f"- 未决澄清冲突（不要自行猜测，按评分要求稳妥表述）：{c.get('label') or '字段'}；主文件={c.get('main_value') or '未抽取'}；附件={c.get('doc_value') or '—'}"
        )
    return "\n".join(lines) or "- （无额外澄清决策）"


def neighbor_block(rows: list[Any] | None, current_seq: int) -> str:
    if not rows:
        return ""
    lines = []
    for row in rows:
        seq = int(getattr(row, "seq", 0) or 0)
        if abs(seq - current_seq) != 1:
            continue
        body = (getattr(row, "body", "") or "").strip().replace("\n", " ")
        if body:
            lines.append(f"- 第 {seq} 章《{getattr(row, 'title', '')}》摘要：{body[:160]}…")
    return "\n".join(lines)


def write_user_prompt(
    *,
    extract: dict[str, Any],
    outline: dict[str, Any],
    seq: int,
    title: str,
    strategy: str,
    target_words: int,
    material_block: str,
    neighbor_text: str,
    bidder_text: str,
    decision_text: str,
    cfg: Settings,
) -> str:
    """写作子 Agent 的 ContextPack：把读标依据尽量完整带入每一章。"""
    budget_chars = int(cfg.agent_context_budget_tokens / 0.8)
    score_text = section_score_block(extract, outline, seq)
    checklist = (
        f"\n\n{commitment_checklist(extract_fact_values(extract))}"
        if strategy == "llm" and is_commitment_carrier(title, [score_text])
        else ""
    )
    core = (
        f"【项目台账（权威）】\n{facts_block(extract)}\n\n"
        f"【投标人已维护资料（唯一企业事实来源，只能引用，不得编造）】\n{bidder_text}\n\n"
        f"【本章标题】{title}\n"
        f"【章节策略】{strategy}\n"
        f"【目标字数】约 {target_words} 字\n\n"
        f"【本章对应评分项与评分标准（必须逐条实质响应）】\n{score_text}\n\n"
        f"【否决条款与红线（严禁触碰）】\n{veto_block(extract)}\n\n"
        f"【澄清与口径】\n{decision_text}"
        f"{checklist}\n"
    )
    rest_budget = max(600, int((budget_chars - len(core)) / 0.7))
    material_budget = int(rest_budget * 0.65)
    neighbor_budget = max(120, rest_budget - material_budget - 200)
    material, _ = trim_to_tokens(material_block or "【企业素材】\n- 暂无检索到可用素材", material_budget)
    neighbors, _ = trim_to_tokens(neighbor_text or "- 无相邻章节摘要", neighbor_budget)
    return (
        f"{core}\n\n"
        f"{material}\n\n"
        f"【相邻章节摘要（避免重复与衔接突兀）】\n{neighbors}\n\n"
        "写作要求：\n"
        "- 每章都只能依据上面的项目台账、评分标准、否决条款、澄清口径、投标人资料和企业素材写作；\n"
        "- 投标人资料是唯一企业事实来源；企业素材只用于学习表达方式，不得把素材里的公司名、项目名、业绩、人员、金额、案例当成本公司事实；\n"
        "- 逐条回应评分标准中的考核点，写出具体做法、流程、指标或组织安排，不要只喊口号；\n"
        "- 涉及业绩、人员、产品、资质时优先逐字使用投标人已维护资料；未维护的信息写【待填写】，不得编造或改写金额与名称；\n"
        "- 不写正文自带的“第X章/节”编号，不出现自我否定或废标类措辞；\n"
        "- 只输出正文纯文本，不要标题、不要 Markdown、不要解释。"
    )


def review_context_block(
    extract: dict[str, Any],
    bidder_text: str,
    decision_text: str,
) -> str:
    return (
        f"【项目台账（权威）】\n{facts_block(extract)}\n\n"
        f"【全部评分项与评分标准】\n{all_score_block(extract)}\n\n"
        f"【否决条款与红线】\n{veto_block(extract)}\n\n"
        f"【投标人已维护资料（核对是否编造或矛盾）】\n{bidder_text}\n\n"
        f"【澄清与口径】\n{decision_text}"
    )


def fix_context_block(
    *,
    extract: dict[str, Any],
    outline: dict[str, Any],
    seq: int,
    bidder_text: str,
    decision_text: str,
) -> str:
    return (
        f"【本章对应评分标准】\n{section_score_block(extract, outline, seq)}\n\n"
        f"【项目台账（权威）】\n{facts_block(extract)}\n\n"
        f"【否决条款与红线】\n{veto_block(extract)}\n\n"
        f"【投标人已维护资料（只能引用，不得编造）】\n{bidder_text}\n\n"
        f"【澄清与口径】\n{decision_text}"
    )


def compact_working_memory(
    run: WorkflowRun,
    *,
    findings: dict[str, int],
    phase_note: str,
    recent_action: str,
    decisions: list[dict[str, Any]] | None = None,
    failed_attempts: list[dict[str, Any]] | None = None,
    max_tokens: int = 1200,
) -> dict[str, Any]:
    """确定性更新工作记忆：只保留结构化状态与近期动作，不重写权威事实。"""
    state = dict(run.state or {})
    wm = dict(state.get("working_memory") or {})
    actions = list(wm.get("recent_actions") or [])
    actions.append(recent_action)
    wm.update(
        {
            "run_id": str(run.id),
            "mode": run.mode,
            "goal": "完成一份可导出的投标文件：规则无必须修、独立审查高风险/中风险清零",
            "iteration": run.iteration,
            "phase": run.phase,
            "open_findings": {
                "high": findings.get("high_open", 0),
                "medium": findings.get("medium_open", 0),
                "low": findings.get("low_open", 0),
                "needs_user": findings.get("needs_user", 0),
                "blocking": findings.get("blocking", 0),
            },
            "decisions": decisions if decisions is not None else wm.get("decisions") or [],
            "recent_actions": actions[-6:],
            "failed_attempts": (failed_attempts or wm.get("failed_attempts") or [])[-6:],
            "next_step": phase_note,
        }
    )
    # 超预算时裁剪近期动作（保留最近 4 条），并保存到记忆条目
    if estimate_tokens(json.dumps(wm, ensure_ascii=False)) > max_tokens:
        wm["recent_actions"] = wm["recent_actions"][-4:]
        actions = wm["recent_actions"]
    state["working_memory"] = wm
    run.state = state
    return wm


def search_history(
    session: Session,
    run_id: Any,
    *,
    query: str = "",
    section_id: int | None = None,
    finding_id: Any = None,
    kind: str | None = None,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """从压缩后的摘要/记忆条目里找回内容：先结构化过滤，再关键词。"""
    stmt = select(AgentMemoryEntry).where(AgentMemoryEntry.run_id == run_id)
    if section_id is not None:
        stmt = stmt.where(AgentMemoryEntry.section_id == section_id)
    if finding_id is not None:
        stmt = stmt.where(AgentMemoryEntry.finding_id == finding_id)
    if kind:
        stmt = stmt.where(AgentMemoryEntry.kind == kind)
    q = (query or "").strip()
    if q:
        like = f"%{q}%"
        # 中文短词用 ILIKE 兜底，pg_trgm 可用时同样走索引
        stmt = stmt.where(
            text("summary_text ILIKE :like OR content::text ILIKE :like").bindparams(like=like)
        )
    stmt = stmt.order_by(AgentMemoryEntry.created_at.desc()).limit(max(1, min(limit, 20)))
    rows = list(session.scalars(stmt))
    return [
        {
            "id": r.id,
            "ref": f"memory:{r.id}",
            "kind": r.kind,
            "run_id": str(r.run_id),
            "iteration": r.iteration,
            "section_id": r.section_id,
            "finding_id": str(r.finding_id) if r.finding_id else None,
            "summary": r.summary_text,
            "content": r.content or {},
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]
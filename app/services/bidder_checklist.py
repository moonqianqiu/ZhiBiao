"""读标后的投标人资料补充清单：招标要求 vs 企业资料库，手动与 AI 自动流程共用。"""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.models import Tender
from app.services import bidder_profiles, pipeline

# 采购标的 -> 业务/业绩名称中应出现的关键词（用于适用性风险提示）
SUBJECT_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("服装", ("服装", "制服", "工装", "服饰", "被服", "鞋帽")),
    ("物业", ("物业", "保洁", "安保", "秩序维护")),
    ("餐饮", ("餐饮", "食堂", "配餐")),
    ("环保", ("环保", "环境", "污水", "废气")),
    ("会务", ("会务", "活动", "策划")),
    ("医疗", ("医疗", "医院", "药品", "器械")),
    ("信息化", ("软件", "信息化", "系统", "平台", "数据")),
    ("食材", ("食材", "蔬菜", "粮油", "副食")),
)


def _text(value: Any) -> str:
    return str(value or "").strip()


def _has_any(text: str, words: tuple[str, ...]) -> bool:
    return any(w in text for w in words)


def _item(
    key: str,
    label: str,
    group: str,
    level: str,
    status: str,
    detail: str,
    source: str,
    action_tab: str = "profile",
) -> dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "group": group,
        "level": level,  # must | suggest
        "status": status,  # missing | risk | ok
        "detail": detail,
        "source": source,
        "action_tab": action_tab,
    }


def _detect_subject(tender: Tender) -> tuple[str, tuple[str, ...]] | None:
    head = f"{tender.filename or ''}"
    try:
        extract = pipeline.read_artifact(tender.id, "extract") or {}
        facts = {str(f.get("fact_key")): _text(f.get("value")) for f in extract.get("facts") or [] if isinstance(f, dict)}
        head += " " + " ".join(str(v) for v in facts.values())
    except Exception:  # noqa: BLE001
        pass
    for label, words in SUBJECT_RULES:
        if label in head or _has_any(head, words):
            return label, words
    return None


def needs_ack(checklist: dict[str, Any], state: dict[str, Any] | None) -> bool:
    """自动流程是否需要在前置阶段暂停确认：有阻断项且用户尚未确认按现有资料继续。"""
    if (state or {}).get("bidder_checklist_ack"):
        return False
    return not bool(checklist.get("ready"))


def auto_ack_in_full_auto(
    checklist: dict[str, Any],
    state: dict[str, Any] | None,
    mode: str,
    enabled: bool = True,
) -> bool:
    """全 AI 自动写标：资料有缺口时按现有资料继续（不编造），不暂停等待人工确认。"""
    return bool(enabled) and mode == "full" and needs_ack(checklist, state)


def build_checklist(session: Session, tender_id: UUID) -> dict[str, Any]:
    tender = session.get(Tender, tender_id)
    if tender is None:
        return {"items": [], "counts": {}, "blocking": [], "ready": True, "summary": "招标文件不存在", "subject": ""}
    bidder = bidder_profiles.profile_for_tender(session, tender)
    extract = pipeline.read_artifact(tender_id, "extract") or {}
    facts = [f for f in extract.get("facts") or [] if isinstance(f, dict)]
    fact_text = " ".join(
        _text(f.get("value")) + " " + _text(f.get("label")) + " " + _text(f.get("fact_key")) for f in facts
    )
    score_text = " ".join(
        f"{s.get('factor') or ''} {s.get('standard') or ''}" for s in extract.get("scores") or [] if isinstance(s, dict)
    )
    reject_text = " ".join(
        f"{r.get('reason') or ''} {r.get('item') or ''} {r.get('detail') or ''}"
        for r in extract.get("rejects") or []
        if isinstance(r, dict)
    )
    outline = pipeline.read_artifact(tender_id, "outline") or {}
    outline_text = " ".join(str(s.get("title") or "") for s in outline.get("sections") or [] if isinstance(s, dict))
    all_text = f"{tender.filename or ''} {fact_text} {score_text} {reject_text} {outline_text}"
    extra = (bidder.extra or {}) if bidder is not None else {}
    performances = [p for p in (extra.get("performances") or []) if isinstance(p, dict)]
    personnel = [p for p in (extra.get("personnel") or []) if isinstance(p, dict)]
    stamps = (bidder.stamps or []) if bidder is not None else []
    stamp_kinds = {str(s.get("kind") or "") for s in stamps if isinstance(s, dict)}
    quote = ((tender.meta or {}).get("quote") or {}) if tender is not None else {}

    def val(name: str) -> str:
        return _text(getattr(bidder, name, "")) if bidder is not None else ""

    items: list[dict[str, Any]] = []

    def add_field(key: str, label: str, group: str, level: str, source: str, action: str = "profile") -> None:
        v = val(key)
        if v:
            items.append(_item(key, label, group, level, "ok", f"已填写：{v[:60]}", source))
        else:
            items.append(_item(key, label, group, level, "missing", "企业资料库未填写", source, action))

    # 1) 基础工商与联系人（核心必须）
    for key, label in (
        ("company_name", "单位名称"),
        ("credit_code", "统一社会信用代码"),
        ("legal_rep", "法定代表人"),
        ("address", "注册地址"),
        ("authorized_rep", "授权代表 / 委托代理人"),
        ("phone", "联系电话"),
    ):
        add_field(key, label, "基础信息", "must", "所有项目通用")
    for key, label in (
        ("email", "电子邮箱"),
        ("bank_name", "开户银行"),
        ("bank_account", "银行账号"),
        ("contact_person", "联系人"),
        ("office_address", "办公地址"),
    ):
        add_field(key, label, "基础信息", "suggest", "投标文件常用信息")

    # 2) 资格资质与体系
    qual_required = _has_any(all_text, ("资质", "资格", "许可证", "等级证书"))
    add_field("qualification", "资质类别及等级", "资质与认证", "must" if qual_required else "suggest",
              "招标文件提及资质/资格要求" if qual_required else "投标文件常用资质信息")
    if qual_required or val("qualification"):
        for key, label in (("qualification_no", "资质证书编号"), ("qualification_expiry", "资质有效期")):
            add_field(key, label, "资质与认证", "must" if qual_required else "suggest", "资质证书核验")
    # 资质匹配性：招标文件明确要求的资质名称是否体现在企业资质中
    qual_source = " ".join(
        str(f.get("value") or "") for f in facts if "qualification" in str(f.get("fact_key") or "").lower()
    ) or fact_text
    for m in re.finditer(r"具备([^；。；]+?资质)", qual_source):
        raw_need = m.group(1).strip()
        need = re.sub(r"资质$", "", raw_need).strip()
        base = re.sub(r"(?:及以上|或以上|以上)$", "", need).strip()
        base = re.sub(r"(?:三级|二级|一级|甲级|乙级|丙级)$", "", base).strip()
        if len(base) >= 4 and val("qualification") and base not in val("qualification"):
            items.append(_item(
                "qualification.match", f"资质匹配：{base}", "资质与认证", "must", "risk",
                f"招标文件要求「{raw_need}」，企业资料库资质为「{val('qualification')}」，请补充对应资质或确认是否满足",
                "招标文件资质要求", "profile",
            ))
    if _has_any(all_text, ("安全生产许可", "安许")):
        for key, label in (("safety_cert_no", "安全生产许可证编号"), ("safety_cert_expiry", "安全生产许可证有效期")):
            add_field(key, label, "资质与认证", "must", "招标文件要求安全生产许可证")
    if _has_any(all_text, ("ISO", "体系认证", "质量管理体系", "环境管理体系", "职业健康")):
        add_field("iso_cert", "体系认证", "资质与认证", "must", "招标文件提及体系认证")
    if _has_any(all_text, ("信用", "纳税", "社保", "违法记录", "信誉")):
        for key, label in (("credit_rating", "信用等级"), ("no_major_violation", "无重大违法记录")):
            add_field(key, label, "资质与认证", "suggest", "招标文件提及信用/信誉要求")

    # 3) 标的适用性风险：经营范围与业绩
    subject = _detect_subject(tender)
    if subject:
        label, words = subject
        scope = val("business_scope")
        if scope and not _has_any(scope, words):
            items.append(_item(
                "business_scope.subject", "经营范围与本项目标的匹配性", "适用性风险", "must", "risk",
                f"本项目标的涉及「{label}」，但资料库经营范围未体现相关业务，请确认是否具备供货/服务能力并补充真实资料",
                f"招标文件标的：{label}", "profile",
            ))
        valid_perf = [p for p in performances if _text(p.get("name")) and _text(p.get("proof"))]
        matched = [p for p in valid_perf if _has_any(_text(p.get("name")) + " " + _text(p.get("subject")), words)]
        if matched:
            items.append(_item("performance.subject", "类似业绩匹配性", "适用性风险", "must", "ok",
                               f"已有 {len(matched)} 条与本项目标的相关的业绩", f"招标文件标的：{label}", "performances"))
        elif valid_perf:
            items.append(_item("performance.subject", "类似业绩匹配性", "适用性风险", "must", "risk",
                               f"已有 {len(valid_perf)} 条业绩，但名称/标的中未体现「{label}」，不能写成类似业绩，需补充真实同类业绩或改为不承诺",
                               f"招标文件标的：{label}", "performances"))
        else:
            items.append(_item("performance.subject", "类似业绩匹配性", "适用性风险", "must", "missing",
                               f"缺少本项目「{label}」相关业绩", f"招标文件标的：{label}", "performances"))

    # 4) 业绩与人员
    perf_required = _has_any(all_text, ("业绩", "类似项目", "供货经验", "履约经验"))
    valid_perf = [p for p in performances if _text(p.get("name")) and _text(p.get("proof"))]
    if valid_perf:
        items.append(_item("performances", "类似项目业绩", "业绩与人员", "must" if perf_required else "suggest", "ok",
                           f"已有 {len(valid_perf)} 条业绩（项目名称 + 证明材料齐全）", "企业资料库业绩底稿", "performances"))
    else:
        items.append(_item("performances", "类似项目业绩", "业绩与人员", "must" if perf_required else "suggest", "missing",
                           "缺少项目名称与证明材料齐全的业绩记录", "招标文件要求业绩" if perf_required else "投标文件常用材料", "performances"))
    if perf_required:
        incomplete = [p for p in performances if not (_text(p.get("name")) and _text(p.get("proof")))]
        if performances and incomplete:
            items.append(_item("performance.detail", "业绩详细信息", "业绩与人员", "suggest", "missing",
                               f"有 {len(incomplete)} 条业绩信息不完整，建议补充采购人、合同编号、签订日期、标的等", "业绩核验", "performances"))
    people_required = _has_any(all_text, ("项目经理", "项目负责人", "技术负责人", "人员配备", "项目团队", "人员证书"))
    valid_people = [p for p in personnel if _text(p.get("name")) and _text(p.get("role"))]
    if valid_people:
        items.append(_item("personnel", "项目人员配备", "业绩与人员", "must" if people_required else "suggest", "ok",
                           f"已有 {len(valid_people)} 名人员记录", "企业资料库人员底稿", "personnel"))
        if _has_any(all_text, ("项目经理", "项目负责人")) and not any("项目经理" in _text(p.get("role")) or "项目负责人" in _text(p.get("role")) for p in valid_people):
            items.append(_item("personnel.pm", "项目经理 / 项目负责人", "业绩与人员", "must", "missing",
                               "招标文件要求项目负责人，但人员底稿中没有对应岗位", "招标文件人员要求", "personnel"))
    else:
        items.append(_item("personnel", "项目人员配备", "业绩与人员", "must" if people_required else "suggest", "missing",
                           "人员底稿为空，建议补充项目经理、技术负责人等及证书信息", "招标文件人员要求" if people_required else "投标文件常用材料", "personnel"))
    # 关键岗位与安全考核证书匹配
    for role_label in ("企业主要负责人", "安全管理人员"):
        if role_label in all_text and not any(
            role_label in _text(p.get("role")) for p in valid_people
        ):
            items.append(_item(f"personnel.{role_label}", role_label, "业绩与人员", "must", "missing",
                               f"招标文件提及「{role_label}」，人员底稿中未配置对应岗位", "招标文件人员要求", "personnel"))
    cert_all = " ".join(
        _text(p.get("role")) + " " + _text(p.get("cert_name")) + " " + _text(p.get("cert_no")) + " " + _text(p.get("major"))
        for p in valid_people
    )
    if _has_any(all_text, ("建造师",)):
        if "建造师" not in cert_all:
            items.append(_item("personnel.constructor", "建造师注册证书", "业绩与人员", "must", "missing",
                               "招标文件要求建造师注册证书，人员底稿证书中未体现", "招标文件人员要求", "personnel"))
        elif "水利水电" in fact_text and "建造师" in fact_text and not (
            "水利水电" in cert_all and "建造师" in cert_all
        ):
            items.append(_item("personnel.constructor.major", "建造师专业匹配", "业绩与人员", "must", "risk",
                               "招标文件要求水利水电工程专业建造师，人员底稿中建造师专业未体现水利水电", "招标文件人员要求", "personnel"))
    for level in ("A", "B", "C"):
        if (
            re.search(rf"{level}\s*类安全生产考核|{level}\s*证", fact_text)
            and "安全生产考核" in fact_text
            and not re.search(rf"(?:水安|建安)?\s*{level}\s*(?:类)?|{level}\s*类安全生产考核", cert_all)
        ):
            items.append(_item(f"personnel.safety_{level}", f"{level} 类安全生产考核合格证书", "业绩与人员", "must", "missing",
                               f"招标文件要求 {level} 类安全生产考核合格证书，人员底稿中未体现", "招标文件人员要求", "personnel"))

    # 5) 报价
    if _has_any(all_text, ("报价", "开标一览表", "最高限价", "预算金额", "投标总价")):
        quote_filled = bool(_text(quote.get("total")) or _text(quote.get("bid_total")) or quote.get("items"))
        if quote_filled:
            items.append(_item("quote", "投标总价 / 分项报价", "报价", "must", "ok", "报价已录入，可回填开标一览表与明细表", "招标文件报价要求", "quote"))
        else:
            items.append(_item("quote", "投标总价 / 分项报价", "报价", "must", "missing",
                               "尚未录入投标总价 / 分项报价，开标一览表与报价明细将无法回填", "招标文件报价要求", "quote"))

    # 6) 签章
    if _has_any(all_text, ("签字", "盖章", "签章", "公章", "法定代表人")):
        if "company_seal" in stamp_kinds and ("legal_rep_seal" in stamp_kinds or "authorized_sign" in stamp_kinds):
            items.append(_item("stamps", "盖章 / 签字模板", "签章", "must", "ok",
                               f"已上传 {len(stamps)} 个盖章/签字模板", "招标文件签章要求", "stamps"))
        else:
            items.append(_item("stamps", "盖章 / 签字模板", "签章", "must", "missing",
                               "缺少企业公章或法定代表人/授权代表签字模板，导出时无法套用签章", "招标文件签章要求", "stamps"))

    # 7) 产品/制造商/售后
    if _has_any(all_text, ("制造商", "产品名称", "中小企业声明", "品牌", "规格型号", "质保", "售后")):
        for key, label in (
            ("product_name", "主要产品 / 服务名称"),
            ("manufacturer", "生产厂名称"),
            ("warranty_period", "质保期承诺"),
            ("supply_cycle", "供货周期"),
            ("local_service_address", "本地服务网点地址"),
        ):
            add_field(key, label, "产品与售后", "suggest", "招标文件涉及产品/质保/售后")
    if _has_any(all_text, ("中小企业声明", "从业人员", "营业收入", "资产总额")):
        add_field("small_enterprise_type", "中小企业类型", "财务与声明", "must", "招标文件要求中小企业声明函")
        for key, label in (("employees", "从业人员"), ("annual_revenue", "营业收入"), ("total_assets", "资产总额")):
            add_field(key, label, "财务与声明", "must", "中小企业声明函数据")

    # 8) 财务与信用（建议）
    if _has_any(all_text, ("财务", "审计报告", "资产负债", "资信证明", "授信")):
        for key, label in (("annual_revenue", "营业收入"), ("total_assets", "资产总额"), ("debt_ratio", "资产负债率"), ("audit_report_note", "审计报告情况"), ("credit_proof_note", "资信证明情况")):
            add_field(key, label, "财务与声明", "suggest", "招标文件提及财务/资信要求")

    missing = [i for i in items if i["status"] == "missing"]
    risks = [i for i in items if i["status"] == "risk"]
    must_missing = [i for i in missing if i["level"] == "must"]
    suggest_missing = [i for i in missing if i["level"] == "suggest"]
    must_risks = [i for i in risks if i["level"] == "must"]
    blocking = must_missing + must_risks
    ok_count = sum(1 for i in items if i["status"] == "ok")
    ready = len(blocking) == 0
    if ready:
        summary = f"资料库已覆盖当前项目主要要求（已具备 {ok_count} 项）"
    else:
        parts = []
        if must_missing:
            parts.append(f"必须补 {len(must_missing)} 项")
        if must_risks:
            parts.append(f"适用性风险 {len(must_risks)} 项")
        if suggest_missing:
            parts.append(f"建议补 {len(suggest_missing)} 项")
        summary = "资料补充清单：" + "、".join(parts)
    return {
        "tender_id": str(tender_id),
        "subject": subject[0] if subject else "",
        "items": items,
        "blocking": blocking,
        "ready": ready,
        "counts": {
            "total": len(items),
            "ok": ok_count,
            "missing": len(missing),
            "risk": len(risks),
            "must_missing": len(must_missing),
            "suggest_missing": len(suggest_missing),
            "must_risk": len(must_risks),
        },
        "summary": summary,
    }
"""待填清单 → 投标人资料 / 招标文件台账：按占位符上下文猜字段，给出建议值。

只给“能明确对应字段”的空位提建议；日期给低置信度，经营范围、服务范围等
自由文本类给中置信度，其余命中明确关键词的给高置信度。
"""

from __future__ import annotations

import re
from dataclasses import asdict
from datetime import date
from typing import Iterable

# 与 BidderProfile 的文本列保持一致；路由按这份清单读取投标人资料
PROFILE_FIELDS: tuple[str, ...] = (
    "company_name",
    "credit_code",
    "legal_rep",
    "address",
    "bank_name",
    "bank_account",
    "phone",
    "email",
    "company_type",
    "registered_capital",
    "established_at",
    "business_scope",
    "small_enterprise_type",
    "qualification",
    "qualification_no",
    "qualification_expiry",
    "safety_cert_no",
    "safety_cert_expiry",
    "iso_cert",
    "postal_code",
    "bank_branch_no",
    "office_address",
    "authorized_rep",
    "contact_person",
    "employees",
    "annual_revenue",
    "total_assets",
    "industry",
    "product_name",
    "manufacturer",
    "factory_address",
    "component_cost_ratio",
    "key_component",
    "key_process",
    "product_cost_ratio",
)

# 字段 -> 中文名，用于页面提示
FIELD_LABELS: dict[str, str] = {
    "company_name": "单位名称",
    "credit_code": "统一社会信用代码",
    "legal_rep": "法定代表人",
    "address": "地址",
    "bank_name": "开户银行",
    "bank_account": "银行账号",
    "phone": "联系电话",
    "email": "电子邮箱",
    "company_type": "企业类型",
    "registered_capital": "注册资本",
    "established_at": "成立日期",
    "business_scope": "经营范围",
    "small_enterprise_type": "中小企业类型",
    "qualification": "资质类别及等级",
    "qualification_no": "资质证书编号",
    "qualification_expiry": "资质有效期",
    "safety_cert_no": "安全生产许可证编号",
    "safety_cert_expiry": "安全生产许可证有效期",
    "iso_cert": "体系认证",
    "postal_code": "邮政编码",
    "bank_branch_no": "开户行联行号",
    "office_address": "办公地址",
    "authorized_rep": "授权代表",
    "contact_person": "联系人",
    "employees": "从业人员",
    "annual_revenue": "营业收入",
    "total_assets": "资产总额",
    "industry": "所属行业",
    "product_name": "主要产品 / 服务名称",
    "manufacturer": "生产厂名称",
    "factory_address": "生产厂址",
    "component_cost_ratio": "境内组件成本占比",
    "key_component": "关键组件",
    "key_process": "关键工序",
    "product_cost_ratio": "产品成本占比",
    "bid_total": "投标总报价",
    "project_name": "项目名称",
    "project_code": "项目编号",
    "tenderer": "招标人",
    "agency": "招标代理机构",
    "deadline": "投标截止时间",
    "bid_validity": "投标有效期",
    "duration": "工期 / 服务期",
    "quality_standard": "质量标准",
    "site": "项目地点",
    "scope": "招标范围",
    "budget": "预算金额",
    "price_cap": "最高限价",
    "deposit": "投标保证金",
    "contact": "联系方式",
    "date": "日期",
}

# 关键词越长越具体，匹配时优先
KEYWORDS: tuple[tuple[str, str], ...] = (
    # 投标人资料
    ("统一社会信用代码", "credit_code"),
    ("投标人名称", "company_name"),
    ("投标人全称", "company_name"),
    ("供应商名称", "company_name"),
    ("供应商全称", "company_name"),
    ("单位名称", "company_name"),
    ("公司名称", "company_name"),
    ("公司（单位）名称", "company_name"),
    ("企业名称", "company_name"),
    ("法定代表人", "legal_rep"),
    ("法人代表", "legal_rep"),
    ("授权代表", "authorized_rep"),
    ("授权委托人", "authorized_rep"),
    ("委托代理人", "authorized_rep"),
    ("受托人", "authorized_rep"),
    ("代理人", "authorized_rep"),
    ("项目联系人", "contact_person"),
    ("联系人电话", "phone"),
    ("联系人", "contact_person"),
    ("开户行联行号", "bank_branch_no"),
    ("联行号", "bank_branch_no"),
    ("开户银行", "bank_name"),
    ("开户行", "bank_name"),
    ("银行账号", "bank_account"),
    ("账号", "bank_account"),
    ("帐号", "bank_account"),
    ("办公地址", "office_address"),
    ("办公场所", "office_address"),
    ("注册地址", "address"),
    ("通讯地址", "address"),
    ("地址", "address"),
    ("住所", "address"),
    ("邮政编码", "postal_code"),
    ("邮编", "postal_code"),
    ("联系电话", "phone"),
    ("电话", "phone"),
    ("手机", "phone"),
    ("电子邮箱", "email"),
    ("邮箱", "email"),
    ("企业类型", "company_type"),
    ("公司类型", "company_type"),
    ("单位性质", "company_type"),
    ("注册资本", "registered_capital"),
    ("注册资金", "registered_capital"),
    ("成立日期", "established_at"),
    ("成立时间", "established_at"),
    ("经营范围", "business_scope"),
    ("中小企业类型", "small_enterprise_type"),
    ("企业规模", "small_enterprise_type"),
    ("资质类别及等级", "qualification"),
    ("资质等级", "qualification"),
    ("资质类别", "qualification"),
    ("资质证书编号", "qualification_no"),
    ("资质证书号", "qualification_no"),
    ("资质证书有效期", "qualification_expiry"),
    ("资质有效期", "qualification_expiry"),
    ("安全生产许可证编号", "safety_cert_no"),
    ("安全生产许可证号", "safety_cert_no"),
    ("安许证号", "safety_cert_no"),
    ("安全生产许可证有效期", "safety_cert_expiry"),
    ("体系认证", "iso_cert"),
    ("ISO认证", "iso_cert"),
    ("质量体系认证", "iso_cert"),
    # 声明函与产品信息
    ("从业人员", "employees"),
    ("营业收入", "annual_revenue"),
    ("资产总额", "total_assets"),
    ("所属行业", "industry"),
    ("标的名称", "product_name"),
    ("产品名称", "product_name"),
    ("生产厂名称", "manufacturer"),
    ("生产厂", "manufacturer"),
    ("厂名", "manufacturer"),
    ("生产厂址", "factory_address"),
    ("厂址", "factory_address"),
    ("组件成本占比", "component_cost_ratio"),
    ("规定比例", "component_cost_ratio"),
    ("关键组件", "key_component"),
    ("关键工序", "key_process"),
    ("产品成本之和的比例", "product_cost_ratio"),
    ("产品成本占比", "product_cost_ratio"),
    ("中型企业、小型企业、微型企业", "small_enterprise_type"),
    # 招标文件抽取台账
    ("项目名称", "project_name"),
    ("工程名称", "project_name"),
    ("项目编号", "project_code"),
    ("招标编号", "project_code"),
    ("采购编号", "project_code"),
    ("招标代理机构", "agency"),
    ("采购代理机构", "agency"),
    ("代理机构", "agency"),
    ("招标人", "tenderer"),
    ("采购人", "tenderer"),
    ("招标单位", "tenderer"),
    ("采购单位", "tenderer"),
    ("投标截止时间", "deadline"),
    ("截止时间", "deadline"),
    ("开标时间", "deadline"),
    ("投标有效期", "bid_validity"),
    ("计划工期", "duration"),
    ("服务期限", "duration"),
    ("服务期", "duration"),
    ("工期", "duration"),
    ("质量标准", "quality_standard"),
    ("质量要求", "quality_standard"),
    ("投标总报价", "bid_total"),
    ("投标报价", "bid_total"),
    ("总报价", "bid_total"),
    ("质量目标", "quality_standard"),
    ("项目实施地点", "site"),
    ("项目地点", "site"),
    ("实施地点", "site"),
    ("服务地点", "site"),
    ("建设地点", "site"),
    ("招标范围", "scope"),
    ("服务范围", "scope"),
    ("项目范围", "scope"),
    ("服务内容", "scope"),
    ("预算金额", "budget"),
    ("项目预算", "budget"),
    ("采购预算", "budget"),
    ("最高限价", "price_cap"),
    ("招标控制价", "price_cap"),
    ("采购最高限价", "price_cap"),
    ("控制价", "price_cap"),
    ("投标保证金", "deposit"),
    ("保证金金额", "deposit"),
    ("联系方式", "contact"),
    ("日期", "date"),
)

_SIGN_HINTS = ("签字", "盖章", "公章", "签章")
# 自由文本或容易歧义的字段，即使是明确关键词也只给中置信度
_MEDIUM_FIELDS = {"scope"}


def match_field(text: str) -> tuple[str | None, str | None]:
    """在占位符上下文里找最长的字段关键词。"""
    best: tuple[str, str] | None = None
    for keyword, field in KEYWORDS:
        if keyword in text and (best is None or len(keyword) > len(best[0])):
            best = (keyword, field)
    return (best[1], best[0]) if best else (None, None)


def _locate(text: str, pattern: str, occurrence: int = 0, offset: int | None = None) -> int:
    if not text or not pattern:
        return -1
    if offset is not None and 0 <= offset <= len(text) - len(pattern) and text[offset : offset + len(pattern)] == pattern:
        return offset
    idx = -1
    for _ in range(max(0, occurrence) + 1):
        idx = text.find(pattern, idx + 1)
        if idx < 0:
            return -1
    return idx


def match_field_at(
    text: str, pattern: str = "", occurrence: int = 0, offset: int | None = None
) -> tuple[str | None, str | None]:
    """结合占位符在上下文里的位置判断角色，避免“法定代表人授权……”把代理人填成法人。"""
    idx = _locate(text, pattern, occurrence, offset)
    if idx >= 0:
        before = text[max(0, idx - 28) : idx]
        after = text[idx + len(pattern) : idx + len(pattern) + 42]
        tail = text[idx : idx + len(pattern) + 90]
        if re.search(r"(?:现委托|明确授权|授权)\s*$", before) or re.search(
            r"^[^。；，]{0,16}?为(?:本次|我方|本项目).{0,18}?(?:合法)?代理人", after
        ):
            return "authorized_rep", "委托代理人"
        if re.search(r"本人\s*$", before) or ("系" in after[:12] and "法定代表人" in tail[:80]):
            return "legal_rep", "法定代表人"
        if "法定代表人" in before and any(hint in before for hint in _SIGN_HINTS):
            # “法定代表人或授权代表（签字）”是合并落款，后面导出的签字模板也优先授权代表
            if "授权代表" in before or "委托代理人" in before:
                return "authorized_rep", "委托代理人"
            return "legal_rep", "法定代表人"
        if ("委托代理人" in before or "授权代表" in before) and any(hint in before for hint in _SIGN_HINTS):
            return "authorized_rep", "委托代理人"
    return match_field(text)


def suggest(
    placeholders: Iterable,
    profile: dict[str, str],
    facts: dict[str, str],
    today: date | None = None,
) -> list[dict]:
    """给每个占位符配一个建议值；拿不准的标低置信度，不参与自动填。"""
    today = today or date.today()
    out: list[dict] = []
    for item in placeholders:
        full_text = getattr(item, "context", "") or ""
        text = full_text or item.snippet
        field, keyword = match_field_at(
            text,
            getattr(item, "pattern", ""),
            getattr(item, "occurrence", 0),
            getattr(item, "offset", 0) if full_text else None,
        )
        if field is None and full_text:
            field, keyword = match_field_at(item.snippet)
        if field is None:
            continue
        profile_value = (profile.get(field) or "").strip()
        fact_value = (facts.get(field) or "").strip()
        value = profile_value or fact_value
        if profile_value:
            source, source_label = "bidder", "投标人资料"
        elif fact_value:
            source, source_label = "tender", "招标文件台账"
        else:
            source, source_label = "", ""
        if not value and field == "date":
            source, source_label = "today", "默认当天"
            pattern = getattr(item, "pattern", "")
            if getattr(item, "kind", "") == "date" and (
                pattern.startswith("日期") or ("年" in pattern and "月" in pattern)
            ):
                value = f"{today.year}年{today.month}月{today.day}日"
            else:
                value = today.isoformat()
        if not value:
            continue

        confidence = "low" if field == "date" else "high"
        if field == "address" and keyword == "地址":
            confidence = "medium"
        if field in _MEDIUM_FIELDS:
            confidence = "medium"

        note = ""
        if any(hint in item.snippet for hint in _SIGN_HINTS):
            note = "填入文字后仍需盖章或签字"

        out.append(
            {
                **asdict(item),
                "field": field,
                "field_label": FIELD_LABELS[field],
                "keyword": keyword,
                "value": value,
                "confidence": confidence,
                "source": source,
                "source_label": source_label,
                "note": note,
            }
        )
    return out
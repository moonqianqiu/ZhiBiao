"""待填清单 → 投标人资料 / 招标文件台账：按占位符上下文猜字段，给出建议值。

只给“能明确对应字段”的空位提建议；日期给低置信度，经营范围、服务范围等
自由文本类给中置信度，其余命中明确关键词的给高置信度。
"""

from __future__ import annotations

import re
from dataclasses import asdict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable

from app.rules._text import parse_money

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
    "disabled_welfare_unit",
    "company_name_en",
    "business_term",
    "registration_authority",
    "company_website",
    "fax",
    "bidder_role",
    "legal_rep_id_no",
    "legal_rep_phone",
    "office_postal_code",
    "qualification_authority",
    "qualification_issue_date",
    "iso_cert_no",
    "iso_cert_expiry",
    "credit_rating",
    "tax_credit_level",
    "social_insurance_count",
    "no_major_violation",
    "bank_address",
    "basic_account_license_no",
    "authorized_rep_title",
    "authorized_rep_phone",
    "authorization_valid_until",
    "contact_department",
    "contact_title",
    "audit_report_note",
    "debt_ratio",
    "bank_credit_line",
    "credit_proof_note",
    "product_brand",
    "product_model",
    "product_origin",
    "executive_standard",
    "production_license_no",
    "inspection_report_no",
    "warranty_period",
    "supply_cycle",
    "capacity_note",
    "local_service_address",
    "local_service_phone",
    "after_sales_count",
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
    "disabled_welfare_unit": "残疾人福利性单位",
    "company_name_en": "英文名称",
    "business_term": "营业期限",
    "registration_authority": "登记机关",
    "company_website": "公司官网",
    "fax": "传真",
    "bidder_role": "投标人角色",
    "legal_rep_id_no": "法定代表人身份证号",
    "legal_rep_phone": "法定代表人电话",
    "office_postal_code": "办公地址邮编",
    "qualification_authority": "资质发证机关",
    "qualification_issue_date": "资质发证日期",
    "iso_cert_no": "体系认证证书编号",
    "iso_cert_expiry": "体系认证有效期",
    "credit_rating": "信用等级",
    "tax_credit_level": "纳税信用等级",
    "social_insurance_count": "社保参保人数",
    "no_major_violation": "无重大违法记录",
    "bank_address": "开户行地址",
    "basic_account_license_no": "基本户开户许可证编号",
    "authorized_rep_title": "授权代表职务",
    "authorized_rep_phone": "授权代表电话",
    "authorization_valid_until": "授权委托书有效期",
    "contact_department": "联系人部门",
    "contact_title": "联系人职务",
    "audit_report_note": "审计报告情况",
    "debt_ratio": "资产负债率",
    "bank_credit_line": "银行授信额度",
    "credit_proof_note": "资信证明情况",
    "product_brand": "产品品牌",
    "product_model": "规格型号",
    "product_origin": "产地",
    "executive_standard": "执行标准",
    "production_license_no": "生产许可证编号",
    "inspection_report_no": "检测报告编号",
    "warranty_period": "质保期",
    "supply_cycle": "供货周期",
    "capacity_note": "产能 / 库存说明",
    "local_service_address": "本地服务网点地址",
    "local_service_phone": "本地服务网点电话",
    "after_sales_count": "售后人员数量",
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
    ("投标人", "company_name"),
    ("投标供应商名称", "company_name"),
    ("投标供应商全称", "company_name"),
    ("投标供应商", "company_name"),
    ("供应商名称", "company_name"),
    ("供应商全称", "company_name"),
    ("供应商", "company_name"),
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


_CN_DIGITS = "零壹贰叁肆伍陆柒捌玖"
_CN_UNITS4 = ("", "拾", "佰", "仟")
_CN_GROUPS = ("", "万", "亿", "万亿")
_UNITS = ("亿元", "万元", "元", "人", "%", "个", "项", "份", "年", "月", "日")


def _upper_four(n: int) -> str:
    out = ""
    pending_zero = False
    for power in range(3, -1, -1):
        digit = (n // (10**power)) % 10
        if digit == 0:
            if out:
                pending_zero = True
            continue
        if pending_zero:
            out += "零"
            pending_zero = False
        out += _CN_DIGITS[digit] + _CN_UNITS4[power]
    return out


def cny_upper(amount: Decimal) -> str:
    """金额转中文大写（元/角/分），用于自动回填“投标总报价（大写）”。"""
    cents = int((amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if cents == 0:
        return "零元整"
    yuan, rem = divmod(cents, 100)
    jiao, fen = divmod(rem, 10)
    integer = ""
    if yuan:
        groups: list[int] = []
        left = yuan
        while left:
            groups.append(left % 10000)
            left //= 10000
        need_zero = False
        for idx in range(len(groups) - 1, -1, -1):
            group = groups[idx]
            if group == 0:
                if integer:
                    need_zero = True
                continue
            if integer and (need_zero or group < 1000):
                integer += "零"
            integer += _upper_four(group) + _CN_GROUPS[idx]
            need_zero = False
        integer += "元"
    result = integer
    if jiao == 0 and fen == 0:
        return result + "整"
    if jiao:
        result += _CN_DIGITS[jiao] + "角"
    elif integer:
        result += "零"
    if fen:
        result += _CN_DIGITS[fen] + "分"
    return result


def _compact(text: str) -> str:
    return re.sub(r"[\s　:：、，,。.；;（）()]", "", text or "")


def _split_quote_item(raw: str) -> tuple[str, Decimal | None]:
    text = (raw or "").strip()
    match = re.match(r"^(.+?)[\s:：=]+([¥￥]?[\d,，.]+\s*(?:亿元|万元|亿|万|元)?)$", text)
    if match is None:
        match = re.match(r"^(.+?)([¥￥]?[\d,，.]+\s*(?:亿元|万元|亿|万|元)?)$", text)
    if match is None:
        return "", None
    return match.group(1).strip(), parse_money(match.group(2))


def _quote_values(quote: dict | None) -> tuple[str, str, dict[str, str]]:
    if not quote:
        return "", "", {}
    total = parse_money(str(quote.get("total") or ""))
    small = f"¥{total:,.2f}" if total is not None else ""
    upper = "人民币" + cny_upper(total) if total is not None else ""
    items: dict[str, str] = {}
    for raw in quote.get("items") or []:
        name, amount = _split_quote_item(str(raw))
        if name and amount is not None:
            items[_compact(name)] = f"{amount:,.2f}"
    return small, upper, items


def _match_quote_item(pattern: str, snippet: str, items: dict[str, str]) -> str | None:
    haystack = _compact(pattern) + "|" + _compact(snippet)
    for name in sorted(items, key=len, reverse=True):
        if name and name in haystack:
            return name
    return None


def _strip_adjacent_unit(value: str, after: str) -> str:
    """模板空位后已带单位（如“______万元”）时，值里不再重复写一遍。"""
    text = after.lstrip()
    for unit in _UNITS:
        if value.endswith(unit) and text.startswith(unit):
            return value[: -len(unit)].rstrip()
    return value


def match_field(text: str) -> tuple[str | None, str | None]:
    """在文本里找最长的字段关键词。"""
    best: tuple[str, str] | None = None
    for keyword, field in KEYWORDS:
        if keyword in text and (best is None or len(keyword) > len(best[0])):
            best = (keyword, field)
    return (best[1], best[0]) if best else (None, None)


def _nearest_keyword_backward(text: str) -> tuple[str | None, str | None]:
    """找紧邻占位符之前的字段关键词；同一句里多个空位按“离谁最近”归属。"""
    best: tuple[int, int, str, str] | None = None
    for keyword, field in KEYWORDS:
        pos = text.rfind(keyword)
        if pos < 0:
            continue
        end = pos + len(keyword)
        rank = (end, len(keyword))
        if best is None or rank > (best[0], best[1]):
            best = (end, len(keyword), field, keyword)
    return (best[2], best[3]) if best else (None, None)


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
        if re.search(r"(?:制造商为|生产厂(?:名)?为|厂名为)\s*$", before[-16:]):
            return "manufacturer", "制造商"
        # 声明函“参加（单位名称）的（项目名称）采购活动”：这里的单位是采购人，不是投标人
        if re.search(r"参加\s*$", before) and pattern.strip() in (
            "（单位名称）",
            "（采购人名称）",
            "（招标人名称）",
            "（采购单位名称）",
        ):
            return "tenderer", "招标人"
        # 占位符本身带中文标签时优先认它，例如“（项目名称）”“（标的名称）”
        if pattern.strip():
            pfield, pkeyword = match_field(pattern)
            if pfield:
                return pfield, pkeyword
        # 否则只看紧挨占位符之前的最近关键词，避免同一句里其它字段抢匹配
        nearest_field, nearest_keyword = _nearest_keyword_backward(before)
        if nearest_field:
            return nearest_field, nearest_keyword
        # 最后才看紧邻占位符之后的一小段
        return match_field(after[:24]) if after else (None, None)
    return match_field(text)


def suggest(
    placeholders: Iterable,
    profile: dict[str, str],
    facts: dict[str, str],
    today: date | None = None,
    quote: dict | None = None,
) -> list[dict]:
    """给每个占位符配一个建议值；拿不准的标低置信度，不参与自动填。"""
    today = today or date.today()
    quote_total, quote_upper, quote_items = _quote_values(quote)
    out: list[dict] = []
    for item in placeholders:
        full_text = getattr(item, "context", "") or ""
        text = full_text or item.snippet
        pattern = getattr(item, "pattern", "")
        field, keyword = match_field_at(
            text,
            pattern,
            getattr(item, "occurrence", 0),
            getattr(item, "offset", 0) if full_text else None,
        )
        if field is None and full_text:
            field, keyword = match_field_at(item.snippet)
        quote_item = _match_quote_item(pattern, item.snippet, quote_items)
        if quote_item:
            out.append(
                {
                    **asdict(item),
                    "field": "quote_item",
                    "field_label": quote_item,
                    "keyword": quote_item,
                    "value": quote_items[quote_item],
                    "confidence": "high",
                    "source": "quote",
                    "source_label": "报价录入",
                    "note": "",
                }
            )
            continue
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
        if field == "bid_total" and quote_total:
            value = quote_upper if ("大写" in pattern or "大写" in item.snippet) else quote_total
            source, source_label = "quote", "报价录入"
        if not value and field == "date":
            source, source_label = "today", "默认当天"
            if getattr(item, "kind", "") == "date" and (
                pattern.startswith("日期") or ("年" in pattern and "月" in pattern)
            ):
                value = f"{today.year}年{today.month}月{today.day}日"
            else:
                value = today.isoformat()
        if not value:
            continue
        if pattern and all(ch in "_＿*" for ch in pattern) and full_text:
            idx = _locate(full_text, pattern, getattr(item, "occurrence", 0), getattr(item, "offset", None))
            if idx >= 0:
                value = _strip_adjacent_unit(value, full_text[idx + len(pattern) : idx + len(pattern) + 8])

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


def _truthy_choice(value: str) -> bool | None:
    text = (value or "").strip().lower()
    if text in ("是", "true", "1", "yes", "属于"):
        return True
    if text in ("否", "false", "0", "no", "不属于"):
        return False
    return None


_DECL_START_HINTS = ("郑重声明", "根据《财政部", "财库〔2017〕141", "财库[2017]141")
_DECL_SIGN_LINE = re.compile(
    r"^(?:单位名称|公司名称|投标人|供应商|日期|盖章|签章|公章|法定代表人|授权代表|签字)"
    r"[^\n]{0,24}[：:]"
)


def _apply_dual_welfare_choice(
    blocks: list[dict],
    no_idx: int,
    yes_idx: int,
    is_welfare: bool,
    facts: dict[str, str],
) -> tuple[list[dict], int]:
    out = [dict(block) for block in blocks]
    changed = 0
    tenderer = (facts.get("tenderer") or "").strip()
    project_name = (facts.get("project_name") or "").strip()
    if is_welfare:
        no_text = out[no_idx]["text"]
        if not no_text.lstrip().startswith("☑"):
            new_no = re.sub(r"^[□☐■☑]\s*", "□", no_text.lstrip())
            if new_no != no_text:
                out[no_idx]["text"] = new_no
                changed += 1
        yes_text = out[yes_idx]["text"].lstrip()
        new_yes = re.sub(r"^[□☐■☑]\s*", "☑", yes_text)
        if tenderer:
            updated = re.sub(r"[_＿]{2,}\s*单位", f"{tenderer}单位", new_yes, count=1)
            if updated != new_yes:
                new_yes = updated
                changed += 1
        if project_name:
            updated = re.sub(r"的\s*[_＿]{2,}\s*项目", f"的{project_name}项目", new_yes, count=1)
            if updated != new_yes:
                new_yes = updated
                changed += 1
        if new_yes != out[yes_idx]["text"]:
            out[yes_idx]["text"] = new_yes
            changed += 1
        return out, changed

    no_text = out[no_idx]["text"].lstrip()
    new_no = re.sub(r"^[□☐■☑]\s*", "☑", no_text)
    if new_no != out[no_idx]["text"]:
        out[no_idx]["text"] = new_no
        changed += 1
    yes_text = out[yes_idx]["text"].lstrip()
    ends_sentence = yes_text.endswith(("。", "；", ";", "！"))
    new_yes = re.sub(
        r"^[□☐■☑]\s*属于符合条件的残疾人福利性单位.*$",
        "□属于符合条件的残疾人福利性单位（本项目不适用）。",
        yes_text,
    )
    if new_yes != out[yes_idx]["text"]:
        out[yes_idx]["text"] = new_yes
        changed += 1
    dropped: set[int] = set()
    if not ends_sentence:
        for idx in range(yes_idx + 1, len(out)):
            if out[idx].get("type") != "text":
                break
            dropped.add(idx)
            if str(out[idx].get("text") or "").endswith(("。", "；", ";", "！")):
                break
    if dropped:
        out = [block for i, block in enumerate(out) if i not in dropped]
        changed += len(dropped)
    return out, changed


def apply_declaration_choices(
    blocks: list[dict], profile: dict[str, str], facts: dict[str, str]
) -> tuple[list[dict], int]:
    """根据投标人企业属性处理声明函。

    支持两种模板：
    1. 带“属于 / 不属于”两个勾选分支的残疾人福利性单位声明函；
    2. 只印肯定声明正文、备注“若无则写无此情形”的模板（如直接从招标格式照录）。
       资料为否时整段改为“无此情形”并保留落款，资料为是时回填招标人与项目名称。
    """
    is_welfare = _truthy_choice(profile.get("disabled_welfare_unit") or "")
    if is_welfare is None:
        return blocks, 0
    text_blocks = [
        (i, str(block.get("text") or ""))
        for i, block in enumerate(blocks)
        if block.get("type") == "text"
    ]
    no_idx = next((i for i, text in text_blocks if "不属于符合条件的残疾人福利性单位" in text), None)
    yes_idx = next(
        (i for i, text in text_blocks if "属于符合条件的残疾人福利性单位" in text and i != no_idx),
        None,
    )
    if no_idx is not None and yes_idx is not None:
        return _apply_dual_welfare_choice(blocks, no_idx, yes_idx, is_welfare, facts)

    joined = "\n".join(text for _, text in text_blocks)
    if (
        no_idx is None
        and yes_idx is None
        and "残疾人福利性单位" in joined
        and "郑重声明" in joined
        and ("参加" in joined or "提供本单位" in joined)
    ):
        start = next(
            (i for i, text in text_blocks if any(hint in text for hint in _DECL_START_HINTS)),
            None,
        )
        if start is not None:
            if is_welfare:
                out = [dict(block) for block in blocks]
                changed = 0
                tenderer = (facts.get("tenderer") or "").strip()
                project_name = (facts.get("project_name") or "").strip()
                for i, text in text_blocks:
                    if i < start:
                        continue
                    new_text = text
                    if tenderer:
                        new_text = re.sub(r"[_＿]{2,}\s*单位", f"{tenderer}单位", new_text, count=1)
                    if project_name:
                        new_text = re.sub(
                            r"的\s*[_＿]{2,}\s*项目", f"的{project_name}项目", new_text, count=1
                        )
                    if new_text != text:
                        out[i]["text"] = new_text
                        changed += 1
                return out, changed
            head = [dict(block) for block in blocks[:start]]
            signatures = [
                dict(block)
                for block in blocks[start:]
                if block.get("type") == "text"
                and _DECL_SIGN_LINE.match(str(block.get("text") or "").strip())
            ]
            return [*head, {"type": "text", "text": "无此情形。"}, *signatures], 1
    return blocks, 0

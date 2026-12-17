"""待填清单 → 投标人资料：按占位符上下文猜字段，给出建议值。"""

from __future__ import annotations

from dataclasses import asdict
from datetime import date
from typing import Iterable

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
    "project_name": "项目名称",
    "project_code": "项目编号",
    "tenderer": "招标人",
    "date": "日期",
}

# 关键词越长越具体，匹配时优先
KEYWORDS: tuple[tuple[str, str], ...] = (
    ("统一社会信用代码", "credit_code"),
    ("投标人名称", "company_name"),
    ("供应商名称", "company_name"),
    ("单位名称", "company_name"),
    ("公司名称", "company_name"),
    ("法定代表人", "legal_rep"),
    ("法人代表", "legal_rep"),
    ("银行账号", "bank_account"),
    ("开户银行", "bank_name"),
    ("开户行", "bank_name"),
    ("注册地址", "address"),
    ("通讯地址", "address"),
    ("联系电话", "phone"),
    ("电子邮箱", "email"),
    ("项目名称", "project_name"),
    ("工程名称", "project_name"),
    ("项目编号", "project_code"),
    ("招标编号", "project_code"),
    ("采购编号", "project_code"),
    ("招标人", "tenderer"),
    ("采购人", "tenderer"),
    ("信用代码", "credit_code"),
    ("地址", "address"),
    ("住所", "address"),
    ("账号", "bank_account"),
    ("帐号", "bank_account"),
    ("电话", "phone"),
    ("手机", "phone"),
    ("邮箱", "email"),
    ("日期", "date"),
)

_SIGN_HINTS = ("签字", "盖章", "公章", "签章")


def match_field(text: str) -> tuple[str | None, str | None]:
    """在占位符上下文里找最长的字段关键词。"""
    best: tuple[str, str] | None = None
    for keyword, field in KEYWORDS:
        if keyword in text and (best is None or len(keyword) > len(best[0])):
            best = (keyword, field)
    return (best[1], best[0]) if best else (None, None)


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
        field, keyword = match_field(item.snippet)
        if field is None:
            continue
        value = profile.get(field) or facts.get(field) or ""
        if not value and field == "date":
            if getattr(item, "kind", "") == "date":
                value = f"{today.year}年{today.month}月{today.day}日"
            else:
                value = today.isoformat()
        if not value:
            continue

        confidence = "low" if field == "date" else "high"
        if field == "address" and keyword == "地址":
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
                "note": note,
            }
        )
    return out

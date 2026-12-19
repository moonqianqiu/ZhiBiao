"""跨文件一致性对账：澄清 / 答疑里的关键字段 vs 主招标文件台账。

只做“字段级对账”，不做语义改写合并：
主文件的值取自抽取台账（``tender_facts``），附件值用带字段名的行内规则抽取。
判断口径保守——认不出具体值就不算冲突，宁可给 ``unverifiable`` 也不冒充一致。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.models import DocumentPage, TenderDocument, TenderFact

# 对账字段：顺序即界面顺序
FACT_LABELS: dict[str, str] = {
    "deadline": "投标截止时间",
    "budget": "预算金额",
    "price_cap": "最高限价",
    "deposit": "投标保证金",
    "bid_validity": "投标有效期",
    "duration": "工期 / 服务期",
    "project_code": "项目编号",
    "project_name": "项目名称",
}

# 每个字段的字段名候选，命中后取冒号后的内容
FACT_ALIASES: dict[str, tuple[str, ...]] = {
    "deadline": (
        "投标截止时间",
        "投标文件递交截止时间",
        "递交投标文件截止时间",
        "响应文件递交截止时间",
        "响应文件提交截止时间",
        "递交截止时间",
        "投标截止日期",
        "截止时间",
    ),
    "budget": ("招标预算", "预算金额", "采购预算", "项目预算", "预算价"),
    "price_cap": ("最高限价", "招标控制价", "控制价", "拦标价", "最高投标限价"),
    "deposit": ("投标保证金", "保证金金额", "磋商保证金"),
    "bid_validity": ("投标有效期", "响应有效期", "磋商有效期"),
    "duration": ("计划工期", "工期", "服务期", "交货期", "履约期限", "合同履行期限"),
    "project_code": ("项目编号", "招标编号", "采购编号", "项目编码", "标段编号"),
    "project_name": ("项目名称", "工程名称", "采购项目名称"),
}

# 附件里表示“改成别的值”的说法：出现时优先取它后面的值
CHANGE_WORDS = ("变更为", "修改为", "调整为", "改为", "更正为", "延期至", "顺延至", "延至")

# 答疑文本里的提问标记：命中就跳过该行，避免把问句当成取值
QUESTION_HINTS = ("是否", "能否", "可否", "请问")

_COLON_RE = re.compile(r"[：:]\s*")
_COLON_SPLIT_RE = re.compile(r"[：:]")
_DATE_RE = re.compile(r"(\d{4})\s*[-/年．.]\s*(\d{1,2})\s*[-/月．.]\s*(\d{1,2})\s*日?")
# 时间既可能写 14:00，也可能写 14点00分 / 14 时 00 分
_TIME_RE = re.compile(r"(\d{1,2})\s*(?:[:：]|点|时)\s*(\d{1,2})?\s*分?")
_AMOUNT_RE = re.compile(r"(\d[\d,，]*(?:\.\d+)?)\s*(亿元|万元|万|元)")
_CODE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-—_/（）()\[\]【】#. ]{2,39}")
_DURATION_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(个?\s*(?:日历天|工作日|天|月|年|周))")

_AMOUNT_UNIT = {"元": Decimal(1), "万": Decimal(10000), "万元": Decimal(10000), "亿元": Decimal(100000000)}

QUOTE_LIMIT = 220


@dataclass
class Candidate:
    fact_key: str
    value: str
    page: int
    quote: str


@dataclass
class Finding:
    fact_key: str
    label: str
    state: str  # conflict | consistent | unverifiable
    main_value: str = ""
    main_page: int | None = None
    doc_value: str = ""
    document_id: UUID | None = None
    document_name: str = ""
    doc_type: str = ""
    doc_type_label: str = ""
    page: int | None = None
    quote: str = ""
    message: str = ""
    extra: dict[str, Any] = field(default_factory=dict)
    # 同一字段在多个附件里都出现时，除主条目外把其余来源一并带上
    sources: list[dict[str, Any]] = field(default_factory=list)

    def as_source(self) -> dict[str, Any]:
        return {
            "document_id": str(self.document_id) if self.document_id else None,
            "document_name": self.document_name,
            "doc_type": self.doc_type,
            "doc_type_label": self.doc_type_label,
            "page": self.page,
            "doc_value": self.doc_value,
            "state": self.state,
            "message": self.message,
            "quote": self.quote,
        }

    def as_dict(self) -> dict[str, Any]:
        return {
            "fact_key": self.fact_key,
            "label": self.label,
            "state": self.state,
            "main_value": self.main_value,
            "main_page": self.main_page,
            "doc_value": self.doc_value,
            "document_id": str(self.document_id) if self.document_id else None,
            "document_name": self.document_name,
            "doc_type": self.doc_type,
            "doc_type_label": self.doc_type_label,
            "page": self.page,
            "quote": self.quote,
            "message": self.message,
            "sources": self.sources,
        }


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def parse_date(text: str) -> tuple[str, str | None] | None:
    """把各种日期写法归一成 (YYYY-MM-DD, HH:MM|None)；认不出返回 None。"""
    match = _DATE_RE.search(text or "")
    if not match:
        return None
    year, month, day = match.group(1), int(match.group(2)), int(match.group(3))
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return None
    date = f"{year}-{month:02d}-{day:02d}"
    tail = (text or "")[match.end() : match.end() + 16]
    clock = None
    time_match = _TIME_RE.search(tail)
    if time_match:
        hour = int(time_match.group(1))
        minute = int(time_match.group(2) or 0)
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            clock = f"{hour:02d}:{minute:02d}"
    return date, clock


def parse_amount(text: str) -> Decimal | None:
    """把“120万元 / 1,200,000 元 / 1.2 亿元”归一成元；认不出返回 None。"""
    match = _AMOUNT_RE.search(text or "")
    if not match:
        return None
    try:
        number = Decimal(match.group(1).replace(",", "").replace("，", ""))
    except InvalidOperation:
        return None
    return number * _AMOUNT_UNIT.get(match.group(2), Decimal(1))


def _pick_value(text: str, fact_key: str) -> str:
    """从命中行里取出该字段的值：优先取“变更为”之后的内容。"""
    for word in CHANGE_WORDS:
        idx = text.find(word)
        if idx >= 0:
            text = text[idx + len(word) :]
            break
    if fact_key in ("deadline",):
        found = parse_date(text)
        if not found:
            return ""
        date, clock = found
        raw = _DATE_RE.search(text)
        source = raw.group(0) if raw else date
        return f"{source.replace(' ', '')} {clock}" if clock else source.replace(" ", "")
    if fact_key in ("budget", "price_cap", "deposit"):
        match = _AMOUNT_RE.search(text)
        if match:
            return f"{match.group(1)}{match.group(2)}"
        return ""
    if fact_key == "bid_validity":
        match = _DURATION_RE.search(text)
        if match:
            return f"{match.group(1)}{match.group(2)}"
        return ""
    if fact_key == "duration":
        match = _DURATION_RE.search(text)
        if match:
            return f"{match.group(1)}{match.group(2)}"
        return _trim_value(text)
    if fact_key == "project_code":
        value = _trim_value(text, 60)
        if len(_squash(value)) >= 2:
            return value
        match = _CODE_RE.search(text)
        return match.group(0).strip() if match else ""
    return _trim_value(text)


def _trim_value(text: str, limit: int = 60) -> str:
    # 答疑常见“答复：项目编号：XXX”，取最后一个冒号后的内容才干净
    value = _COLON_SPLIT_RE.split(text)[-1].strip()
    value = re.split(r"[，。；;]", value, maxsplit=1)[0].strip()
    return value[:limit]


def extract_candidates(text: str, page: int) -> list[Candidate]:
    """按“字段名 + 冒号”从一页文本里抽候选值，一行最多算一个字段。

    答疑里常见“问题 1：项目编号是否变更？”这种提问行，这里直接跳过——
    否则会把问句当成字段值，反而把答案行挤掉。
    """
    out: list[Candidate] = []
    seen: set[str] = set()
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    for index, line in enumerate(lines):
        if line.endswith(("？", "?")) or any(h in line for h in QUESTION_HINTS):
            continue
        for key, aliases in FACT_ALIASES.items():
            if key in seen:
                continue
            if not any(alias in line for alias in aliases):
                continue
            # 上下文带上下一行，覆盖“字段名一行、值一行”的排版
            context = line
            tail = _COLON_RE.split(line, maxsplit=1)
            if (len(tail) == 1 or not tail[1].strip()) and index + 1 < len(lines):
                context = f"{line} {lines[index + 1]}"
            value = _pick_value(context, key)
            if not value:
                continue
            seen.add(key)
            out.append(
                Candidate(fact_key=key, value=value, page=page, quote=context[:QUOTE_LIMIT])
            )
    return out


def _same_text(left: str, right: str) -> bool:
    a, b = _squash(left), _squash(right)
    if not a or not b:
        return False
    return a == b or a in b or b in a


def compare_fact(
    fact_key: str, main_value: str, doc_value: str
) -> tuple[str, str]:
    """返回 (state, message)。"""
    if not _squash(main_value):
        return "unverifiable", "主招标文件未抽到该字段，无法核对"
    if not _squash(doc_value):
        return "unverifiable", "附件里没读到具体值"

    if fact_key == "deadline":
        main_date = parse_date(main_value)
        doc_date = parse_date(doc_value)
        if not main_date or not doc_date:
            return "unverifiable", "日期写法无法归一，需人工核对"
        if main_date[0] != doc_date[0]:
            return "conflict", f"日期不一致：{main_date[0]} → {doc_date[0]}"
        if main_date[1] and doc_date[1] and main_date[1] != doc_date[1]:
            return "conflict", f"同一天但时间不一致：{main_date[1]} → {doc_date[1]}"
        return "consistent", "截止时间与主文件一致"

    if fact_key in ("budget", "price_cap", "deposit"):
        main_amount = parse_amount(main_value)
        doc_amount = parse_amount(doc_value)
        if main_amount is None or doc_amount is None:
            return "unverifiable", "金额写法无法归一，需人工核对"
        if main_amount == doc_amount:
            return "consistent", "金额与主文件一致"
        diff = doc_amount - main_amount
        direction = "上调" if diff > 0 else "下调"
        return "conflict", f"金额{direction}：{main_amount} → {doc_amount} 元"

    if fact_key == "bid_validity":
        main_days = _DURATION_RE.search(main_value)
        doc_days = _DURATION_RE.search(doc_value)
        if main_days and doc_days:
            if _squash(main_days.group(0)) == _squash(doc_days.group(0)):
                return "consistent", "有效期与主文件一致"
            return "conflict", f"有效期变更：{main_days.group(0)} → {doc_days.group(0)}"
        if _same_text(main_value, doc_value):
            return "consistent", "有效期与主文件一致"
        return "unverifiable", "有效期写法无法归一，需人工核对"

    if fact_key == "duration":
        main_days = _DURATION_RE.search(main_value)
        doc_days = _DURATION_RE.search(doc_value)
        if main_days and doc_days:
            if _squash(main_days.group(0)) == _squash(doc_days.group(0)):
                return "consistent", "工期与主文件一致"
            return "conflict", f"工期变更：{main_days.group(0)} → {doc_days.group(0)}"

    if _same_text(main_value, doc_value):
        return "consistent", "与主文件一致"
    return "conflict", "与主文件写法不同，请确认是否已变更"


def _fact_text(row: TenderFact) -> str:
    """台账把数值和单位分两列存，比较前拼回去（300 + 万元 → 300万元）。"""
    value = (row.value or "").strip()
    unit = (row.unit or "").strip()
    if unit and unit not in value:
        return f"{value}{unit}"
    return value


def build_consistency(
    session: Session, tender_id: UUID
) -> dict[str, Any]:
    """主文件台账 vs 澄清 / 答疑附件，逐字段给三态结论。

    同一个字段可能在多份附件里都提到（例如澄清和答疑都写了项目编号），
    这里按字段合并成一条：结论取最严重的（conflict > unverifiable > consistent），
    所有来源并列放进 ``sources``，避免同一字段在表里出现多行。
    """
    facts = {
        row.fact_key: row
        for row in session.scalars(
            select(TenderFact).where(TenderFact.tender_id == tender_id)
        ).all()
    }
    documents = session.scalars(
        select(TenderDocument)
        .where(
            TenderDocument.tender_id == tender_id,
            TenderDocument.doc_type.in_(("clarification", "qa")),
        )
        .order_by(TenderDocument.created_at, TenderDocument.id)
    ).all()

    findings: list[Finding] = []
    for doc in documents:
        pages = session.scalars(
            select(DocumentPage)
            .where(DocumentPage.document_id == doc.id)
            .order_by(DocumentPage.page_no)
        ).all()
        candidates: dict[str, Candidate] = {}
        for page in pages:
            for cand in extract_candidates(page.text, page.page_no):
                candidates.setdefault(cand.fact_key, cand)
        for key in FACT_LABELS:
            cand = candidates.get(key)
            if cand is None:
                continue
            row = facts.get(key)
            main_value = _fact_text(row) if row is not None else ""
            state, message = compare_fact(key, main_value, cand.value)
            findings.append(
                Finding(
                    fact_key=key,
                    label=FACT_LABELS[key],
                    state=state,
                    main_value=main_value,
                    main_page=row.page if row is not None else None,
                    doc_value=cand.value,
                    document_id=doc.id,
                    document_name=doc.filename,
                    doc_type=doc.doc_type,
                    doc_type_label="澄清 / 更正" if doc.doc_type == "clarification" else "答疑",
                    page=cand.page,
                    quote=cand.quote,
                    message=message,
                )
            )

    state_rank = {"conflict": 0, "unverifiable": 1, "consistent": 2}
    grouped: dict[str, list[Finding]] = {}
    for finding in findings:
        grouped.setdefault(finding.fact_key, []).append(finding)

    items: list[Finding] = []
    for group in grouped.values():
        group.sort(key=lambda f: state_rank.get(f.state, 3))
        primary = group[0]
        if len(group) > 1:
            messages: list[str] = []
            for member in group:
                if member.state == primary.state and member.message not in messages:
                    messages.append(member.message)
            primary = replace(primary, message="；".join(messages))
        primary.sources = [member.as_source() for member in group]
        items.append(primary)

    order = {key: i for i, key in enumerate(FACT_LABELS)}
    items.sort(key=lambda f: (state_rank.get(f.state, 3), order.get(f.fact_key, 99)))

    summary = {"conflict": 0, "consistent": 0, "unverifiable": 0}
    for item in items:
        summary[item.state] = summary.get(item.state, 0) + 1

    return {
        "summary": summary,
        "items": [item.as_dict() for item in items],
        "documents": [
            {
                "id": str(doc.id),
                "filename": doc.filename,
                "doc_type": doc.doc_type,
                "pages": doc.page_count,
            }
            for doc in documents
        ],
    }
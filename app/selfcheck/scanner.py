"""读标自检：找招标文件自己前后不一致的地方。

设计口径（与 24 条标书规则区分开）：

- 这里判的是**招标文件本身矛盾**，不判标书。结论不叫“不合格”，叫“两处说法不一样，你自己定哪处算数”。
- 只比对可机读、可复算的东西：金额、期限、日期、名称、编号。语义类（比如“某事项一处说否决、一处说扣分”）
  第一版不做，宁可少报也不乱报。
- 取值必须**紧贴标签**（`标签 [为是：（] 数值单位`），不允许在整句里乱找数字——
  试过窗口式匹配，210 页的施工合同条款里“56 天内采取复工措施”“每月不少于 21 天”全被当成工期。
- 每条结论必须带两处以上原文 + 页码；拿不到原文位置的不输出。
"""

from __future__ import annotations

import re
from decimal import Decimal
from difflib import SequenceMatcher

from pydantic import BaseModel, Field

from app.rules._text import parse_money, same_name, squash

# 同一份文件里，金额差 0.1% 以内算排版差异（3,333,709 与 3333709.29），不算矛盾
AMOUNT_TOLERANCE = Decimal("0.001")
# 名称写法相似度阈值：高于它算同一个名字（“2026-2027 年经开区职工会员普惠活动”与
# “经开区职工会员普惠活动采购项目”是同一项目的简写，不该报）
NAME_SIMILARITY = 0.85

# 单位模板：金额、期限、日期各一套，匹配时拼到标签后面
_MONEY_VALUE = r"[^\d]{0,12}(\d[\d,，]*(?:\.\d+)?)\s*(亿元|万元|亿|万|元)"
# 工期类允许标签与数字之间隔一句定语：“投标有效期：自提交投标文件的截止之日起算 90 日历天”
_TERM_VALUE = r"[^\d]{0,16}(\d+)\s*(日历天|工作日|天|个月|月|年)"
# 时间写法三种都有：“14:00”“14 点 00 分”“14 时 00 分”
_DATE_VALUE = (
    r"[^\d]{0,10}(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日\s*"
    r"(\d{1,2})\s*[:：点时]\s*(\d{1,2})\s*分?"
)
# 表格里常见另一种写法：“投标截止时间 2023-11-14 13:30:00”
_DATE_VALUE_ISO = r"[^\d]{0,10}(\d{4})-(\d{1,2})-(\d{1,2})[T\s]?(\d{1,2})[:：](\d{1,2})"

# 金额类：key → (标签, 展示名)
# 采购预算 / 最高限价 是两个字段（预算 ≥ 限价是常态），不能混在一组里比对，否则正常文件会被误报
_MONEY_LABELS: dict[str, tuple[tuple[str, ...], str]] = {
    "price_cap": (("最高投标限价", "最高限价", "招标控制价"), "最高投标限价"),
    "budget": (("采购预算", "预算金额", "项目预算"), "采购预算"),
    "deposit": (("投标保证金", "保证金金额"), "投标保证金"),
}

# 期限类
_TERM_LABELS: dict[str, tuple[tuple[str, ...], str]] = {
    "duration": (("工期", "服务期", "交货期", "供货期", "合同履行期限"), "工期／服务期"),
    "warranty": (("质保期", "保修期", "缺陷责任期"), "质保期／保修期"),
    "bid_validity": (("投标有效期",), "投标有效期"),
}

# 日期类
_DATE_LABELS: dict[str, tuple[tuple[str, ...], str]] = {
    "deadline": (("投标截止时间", "递交投标文件截止时间", "投标文件递交截止时间"), "投标截止时间"),
    "opening": (("开标时间",), "开标时间"),
}

# 名称类
_NAME_LABELS: dict[str, tuple[tuple[str, ...], str]] = {
    "project_name": (("项目名称", "采购项目名称", "工程名称"), "项目名称"),
    "project_code": (("项目编号", "招标编号", "采购项目编号", "招标项目编号"), "项目编号"),
}

# 名称取值里明显不是“名字”的东西：空占位、交叉引用、说明句、字段罗列
_NAME_NOISE = (
    "见",
    "为准",
    "另行",
    "附表",
    "公告",
    "通知",
    "详见",
    "同上",
    "空白",
    "加盖",
    "编号",
    "名称",
    "报价单位",
    "单位名称",
    "标段名称",
    # 空白表单表格头：解析后标签会串成一串（“项目名称：工程项目地址：发包人”），
    # 这些词出现基本可以断定不是真在写名字，而是表格栏名
    "地址",
    "时间",
    "金额",
    "备注",
    "序号",
    "签章",
    "盖章",
    "签字",
    "日期",
    "无关",
    "电话",
    "职称",
    "身份证",
    "发包人",
    "建设单位",
    "承包人",
    "投标人",
    "招标人",
    "采购人",
)
_PLACEHOLDER = re.compile(r"^[\s_＿\-—·.、，,。:：()（）【】]*$")

# 名字后面紧跟的字段标签：到了这些词就说明名字已经结束
_NAME_CUT = (
    "项目编号",
    "招标编号",
    "采购项目编号",
    "分包编号",
    "标段编号",
    "采购人",
    "招标人",
    "采购单位",
    "采购代理",
    "代理机构",
    "采购方式",
    "项目预算",
    "预算金额",
    "最高限价",
    "最高投标限价",
    "采购需求",
    "服务地点",
    "建设地点",
    "项目地址",
    "地址",
    "联系人",
    "联系电话",
    "标段名称",
    "标题内容",
    "投标总报价",
    "质保期",
    "质量要求",
    "是否响应",
    "合同金额",
    "合同履行",
    "签订时间",
    "地点",
    "设备类别",
    "（",
    "(",
)

# 名称后面紧跟的条款号（“...信息化服务1.1.5落实政府采购政策要求”）：到了编号就是下一个字段了
_CLAUSE_NUMBER = re.compile(r"(?<=[\u4e00-\u9fff）)])\d+(?:\.\d+)+")
# 名字末尾粘上的下一条编号
_TRAILING_ORDINAL = re.compile(r"(?<![0-9.．])\d{1,2}[、.．]?$")

_SENT_SPLIT = re.compile(r"[。；;！？\n]")


class Evidence(BaseModel):
    page: int
    quote: str
    value: str


class Finding(BaseModel):
    key: str
    title: str
    kind: str
    items: list[Evidence] = Field(default_factory=list)
    note: str = ""


class SelfCheckResult(BaseModel):
    findings: list[Finding] = Field(default_factory=list)
    checked_pages: int = 0
    # 每类字段实际扫到几处取值：全 0 说明标签没命中，而不是“文件没问题”
    hits: dict[str, int] = Field(default_factory=dict)

    @property
    def count(self) -> int:
        return len(self.findings)


def _clip(text: str, limit: int = 60) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit] + "…"


def _sentences(page_text: str) -> list[str]:
    # PDF 抽出来的文本常在标签与数值之间断行、断空格（“工期：180 日历\n天”），
    # 这里先抹掉所有空白再切句，否则锚定匹配几乎永远落空。
    text = re.sub(r"[\s\u3000]+", "", page_text or "")
    return [s for s in _SENT_SPLIT.split(text) if s]


def _label_re(labels: tuple[str, ...]) -> str:
    return "(?:" + "|".join(re.escape(x) for x in labels) + ")"


def _term_days(num: int, unit: str) -> int:
    if unit in ("个月", "月"):
        return num * 30
    if unit == "年":
        return num * 365
    return num


def _similar(a: str, b: str) -> bool:
    if same_name(a, b):
        return True
    x, y = squash(a), squash(b)
    if len(x) < 4 or len(y) < 4:
        return False
    return SequenceMatcher(None, x, y).ratio() >= NAME_SIMILARITY


def _collect(
    pages: list[tuple[int, str]], pattern: re.Pattern[str]
) -> list[tuple[str, Evidence, str, int, int]]:
    """按“标签 + 紧贴的数值”收集命中，返回 (归一值, 证据, 所在句, 命中起点, 命中终点)。"""
    out: list[tuple[str, Evidence, str, int, int]] = []
    for page_no, text in pages:
        for sent in _sentences(text):
            for m in pattern.finditer(sent):
                out.append(
                    (
                        m.group(0),
                        Evidence(page=page_no, quote=_clip(sent), value=m.group(0).strip()),
                        sent,
                        m.start(),
                        m.end(),
                    )
                )
    return out


# 命中处附近的标段 / 分包编号：多标段项目每个标段各有自己的限价和保证金，不能跨标段比大小。
# “玮元-A2026064标段编号：一标段”里的项目编号带 4 位以上数字，不能当成标段号。
_LOT_RE = re.compile(
    r"(?<![0-9A-Za-z])(?:第\s*)?([一二三四五六七八九十百]+|\d{1,2})\s*(?:标段|标包|分包|包组|包)"
    r"|(?:标段编号|标段|标包|分包|包号|包)\s*[:：]?\s*([一二三四五六七八九十百]+|\d{1,2})"
)


def _lot_tag(sent: str, start: int, raw: str) -> str:
    window = sent[max(0, start - 16) : start] + raw
    m = _LOT_RE.search(window)
    if not m:
        return ""
    return next((g for g in m.groups() if g), "")


def _money_finding(
    pages: list[tuple[int, str]], key: str, labels: tuple[str, ...], title_label: str
) -> tuple[Finding | None, int]:
    pattern = re.compile(_label_re(labels) + _MONEY_VALUE)
    by_lot: dict[str, list[tuple[Decimal, Evidence]]] = {}
    for raw, ev, sent, start, end in _collect(pages, pattern):
        if sent[end : end + 3].startswith(("以上", "以下", "以内")):
            continue  # “采购预算金额在 1000 万元以上”是门槛条件，不是本项目金额
        amount = parse_money(raw)
        if amount is None or amount <= 0:
            continue
        m = re.search(r"(\d[\d,，]*(?:\.\d+)?)\s*(亿元|万元|亿|万|元)", raw)
        if m:
            ev = ev.model_copy(update={"value": f"{m.group(1)}{m.group(2)}"})
        entries = by_lot.setdefault(_lot_tag(sent, start, raw), [])
        for base, _ in entries:
            denom = base if base else Decimal(1)
            if abs(amount - base) / denom <= AMOUNT_TOLERANCE:
                break
        else:
            entries.append((amount, ev))
    total = sum(len(v) for v in by_lot.values())
    conflicts = [v for v in by_lot.values() if len(v) >= 2]
    if not conflicts:
        return None, total
    flat = [ev for entries in conflicts for _, ev in entries]
    return (
        Finding(
            key=key,
            title=f"{title_label}出现 {len(flat)} 个不同数额",
            kind="money",
            items=flat,
            note="常见原因是前附表改了、正文没跟着改。投标前先书面澄清，别自己按大数或小数猜。",
        ),
        total,
    )


def _term_finding(
    pages: list[tuple[int, str]], key: str, labels: tuple[str, ...], title_label: str
) -> tuple[Finding | None, int]:
    pattern = re.compile(_label_re(labels) + _TERM_VALUE)
    seen: dict[int, Evidence] = {}
    for raw, ev, _sent, _start, _end in _collect(pages, pattern):
        m = re.search(r"(\d+)\s*(日历天|工作日|天|个月|月|年)", raw)
        if not m:
            continue
        # “每月在现场工作不少于 21 天”这类履职要求不是整体工期，跳过
        gap = raw[: m.start()]
        if any(w in gap for w in ("每月", "每年", "不少于", "不得少", "至少", "以上", "以下", "超过")):
            continue
        seen.setdefault(
            _term_days(int(m.group(1)), m.group(2)),
            ev.model_copy(update={"value": f"{m.group(1)}{m.group(2)}"}),
        )
    if len(seen) < 2:
        return None, len(seen)
    return (
        Finding(
            key=key,
            title=f"{title_label}出现 {len(seen)} 种期限",
            kind="term",
            items=list(seen.values()),
            note="期限不一致会影响工期承诺与评分口径，投标前需向招标人书面澄清。",
        ),
        len(seen),
    )


def _date_finding(
    pages: list[tuple[int, str]], key: str, labels: tuple[str, ...], title_label: str
) -> tuple[Finding | None, int]:
    pattern = re.compile(_label_re(labels) + _DATE_VALUE)
    iso_pattern = re.compile(_label_re(labels) + _DATE_VALUE_ISO)
    seen: dict[str, Evidence] = {}
    for pat, inner in ((pattern, _DATE_VALUE), (iso_pattern, _DATE_VALUE_ISO)):
        for raw, ev, _sent, _start, _end in _collect(pages, pat):
            m = re.search(inner, raw)
            if not m:
                continue
            value = (
                f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d} "
                f"{int(m.group(4)):02d}:{int(m.group(5)):02d}"
            )
            seen.setdefault(value, ev.model_copy(update={"value": value}))
    if len(seen) < 2:
        return None, len(seen)
    return (
        Finding(
            key=key,
            title=f"{title_label}出现 {len(seen)} 个不同时间",
            kind="date",
            items=list(seen.values()),
            note="截止时间／开标时间对不上，按较晚的一处准备会直接废标，务必澄清。",
        ),
        len(seen),
    )


def _clean_name(raw: str) -> str:
    """取标签后面的名字：到下一个字段标签或标点就停（PDF 常把整行表格压成一句话）。"""
    value = re.sub(r"^[\s:：为是（(、，,和及]*", "", raw)
    clause = _CLAUSE_NUMBER.search(value)
    if clause and clause.start() > 0:
        value = value[: clause.start()]
    for cut in _NAME_CUT:
        idx = value.find(cut)
        if idx >= 0:
            value = value[:idx]
    value = value.split("，")[0].split(",")[0].strip(" \t、_＿-—")
    # 名字后面紧跟的下一条编号（“...信息化服务3、采购方式”“...信息化服务2.合同履行”）不是名字的一部分
    return _TRAILING_ORDINAL.sub("", value).strip(" \t、_＿-—")


def _name_in_sentence(sent: str, labels: tuple[str, ...]) -> str | None:
    """在一句里找“项目名称：XXX”这种定义式写法。

    跳过 `（项目名称）` 这类**占位引用**——招标文件的格式附件里到处是“致：____（项目名称）”，
    那不是真在写名字，而是让人填的括号。
    """
    for label in labels:
        start = 0
        while True:
            idx = sent.find(label, start)
            if idx < 0:
                break
            start = idx + len(label)
            if idx > 0 and sent[idx - 1] in "（(":
                continue
            prefix = sent[:idx]
            if prefix.count("（") + prefix.count("(") > prefix.count("）") + prefix.count(")"):
                # 括号里并列的字段名（“（项目名称，项目编号/包号）”）是格式附件，不是定义
                continue
            value = _clean_name(sent[start:])
            if not value or len(value) > 60 or value[0] in "）)":
                continue
            if "：" in value or ":" in value:
                continue
            if _PLACEHOLDER.match(value) or any(x in value for x in _NAME_NOISE):
                continue
            if sum(1 for ch in value if "\u4e00" <= ch <= "\u9fff") < 3:
                continue
            return value
    return None


def _name_finding(
    pages: list[tuple[int, str]], key: str, labels: tuple[str, ...], title_label: str
) -> tuple[Finding | None, int]:
    groups: list[list[Evidence]] = []
    hits = 0
    for page_no, text in pages:
        for sent in _sentences(text):
            value = _name_in_sentence(sent, labels)
            if value is None:
                continue
            hits += 1
            ev = Evidence(page=page_no, quote=_clip(sent), value=value)
            for group in groups:
                if _similar(group[0].value, value):
                    group.append(ev)
                    break
            else:
                groups.append([ev])
    if len(groups) < 2:
        return None, hits
    return (
        Finding(
            key=key,
            title=f"{title_label}有 {len(groups)} 种写法",
            kind="name",
            items=[g[0] for g in groups],
            note="名称／编号写法不统一，评标时容易被认定“不是本项目”，标书里统一按一处写。",
        ),
        hits,
    )


def scan_pages(pages: list[tuple[int, str]]) -> SelfCheckResult:
    """pages 是 [(页码, 该页文本)]，纯函数，方便单测。"""
    findings: list[Finding] = []
    hits: dict[str, int] = {}
    for key, (labels, title_label) in _MONEY_LABELS.items():
        f, n = _money_finding(pages, key, labels, title_label)
        hits[key] = n
        if f:
            findings.append(f)
    for key, (labels, title_label) in _TERM_LABELS.items():
        f, n = _term_finding(pages, key, labels, title_label)
        hits[key] = n
        if f:
            findings.append(f)
    for key, (labels, title_label) in _DATE_LABELS.items():
        f, n = _date_finding(pages, key, labels, title_label)
        hits[key] = n
        if f:
            findings.append(f)
    for key, (labels, title_label) in _NAME_LABELS.items():
        f, n = _name_finding(pages, key, labels, title_label)
        hits[key] = n
        if f:
            findings.append(f)
    return SelfCheckResult(findings=findings, checked_pages=len(pages), hits=hits)
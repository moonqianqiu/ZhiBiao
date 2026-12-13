"""四个分支的正文构造：quoted / template / placeholder / llm / heading。

输出统一是"块序列"（段落 / 表格），body 只是给检索和字数统计用的文本视图。
分支不自己做截断和占位符归一——那是 postprocess 的事。
"""

from __future__ import annotations

from app.generation.blocks import blocks_to_text
from app.generation.dto import SectionDraft
from app.rules.context import FactView

_LABELS: dict[str, str] = {
    "project_name": "项目名称",
    "project_code": "项目编号",
    "tenderer": "招标人",
    "agency": "招标代理机构",
    "budget": "预算金额",
    "price_cap": "最高投标限价",
    "duration": "工期/服务期",
    "bid_validity": "投标有效期",
    "deposit": "投标保证金",
    "deadline": "投标截止时间",
    "site": "建设地点",
    "scope": "招标范围",
    "quality_standard": "质量/验收标准",
    "contact": "联系人及电话",
    "qualification_summary": "资格条件",
}

_FORM_FIELDS: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("投标函",), ("project_name", "project_code", "tenderer", "agency", "price_cap", "duration", "bid_validity")),
    (("开标一览表", "报价"), ("project_name", "project_code", "budget", "price_cap", "duration")),
    (("资格", "证明", "声明"), ("project_name", "project_code", "tenderer", "qualification_summary")),
    (("授权委托",), ("project_name", "project_code", "tenderer")),
)

_DEFAULT_FIELDS = ("project_name", "project_code", "tenderer")


def _fields_for(title: str) -> tuple[str, ...]:
    for keys, fields in _FORM_FIELDS:
        if any(k in title for k in keys):
            return fields
    return _DEFAULT_FIELDS


def _fact_text(facts: dict[str, FactView], key: str) -> str:
    f = facts.get(key)
    if f is None or f.state != "ok" or not f.value.strip():
        return f"【待填写：{_LABELS.get(key, key)}】"
    value = f.value.strip()
    if f.unit and f.unit not in value:
        value = f"{value} {f.unit}"
    return value


def build_template_blocks(title: str, facts: dict[str, FactView]) -> tuple[list[dict], list[str]]:
    rows: list[list[str]] = [["项目", "内容"]]
    missing = 0
    for key in _fields_for(title):
        value = _fact_text(facts, key)
        if value.startswith("【待填写"):
            missing += 1
        rows.append([_LABELS.get(key, key), value])
    blocks = [
        {"type": "text", "text": f"（按招标文件格式填写：{title}）"},
        {"type": "table", "rows": rows},
        {"type": "text", "text": "投标人（盖章）：【待填写：单位名称及公章】"},
        {"type": "text", "text": "法定代表人或授权代表（签字）：【待填写：签字】"},
    ]
    warnings = [f"模板章缺 {missing} 个台账字段"] if missing else []
    return blocks, warnings


def build_template_body(title: str, facts: dict[str, FactView]) -> tuple[str, list[str]]:
    blocks, warnings = build_template_blocks(title, facts)
    return blocks_to_text(blocks), warnings


def build_placeholder_blocks(title: str, page: int | None = None) -> list[dict]:
    where = f"（见招标文件第 {page} 页）" if page else ""
    return [
        {"type": "text", "text": f"【此处插入：{title} 扫描件{where}】"},
        {"type": "text", "text": "说明：该章为证照/扫描件类材料，系统不生成正文，需人工插入原件并核对有效期。"},
    ]


def build_placeholder_body(title: str, page: int | None = None) -> str:
    return blocks_to_text(build_placeholder_blocks(title, page))


def build_quoted_fallback(title: str, page: int | None = None) -> tuple[list[dict], list[str]]:
    where = f"第 {page} 页" if page else "格式章"
    blocks = [
        {"type": "text", "text": f"【待照录：{title}，见招标文件{where}】"},
        {"type": "text", "text": "说明：该章应逐字照录招标文件格式，保留表格与签字盖章位。"},
    ]
    return blocks, [f"quoted 章缺少原文（{where}）"]


def base_draft(section_id: int, seq: int, title: str, strategy: str, body: str) -> SectionDraft:
    return SectionDraft(
        id=section_id,
        seq=seq,
        title=title,
        strategy=strategy,
        body=body,
        word_count=len(body),
    )

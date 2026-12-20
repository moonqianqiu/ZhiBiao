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


def _template_kind(title: str) -> str:
    t = title.strip()
    if "封面" in t:
        return "cover"
    if any(k in t for k in ("业绩", "类似项目")):
        return "performance"
    if any(k in t for k in ("人员配备", "项目班子", "团队配备", "拟投入人员", "人员一览表")):
        return "personnel"
    if any(k in t for k in ("分项报价表", "报价明细")):
        return "quote_detail"
    if any(k in t for k in ("开标一览表", "投标报价表")):
        return "quote"
    if any(k in t for k in ("营业执照", "证明文件", "证明资料", "资格审查", "资质证书")):
        return "qualification"
    return "form"


def _needs_signature(title: str) -> bool:
    return any(k in title for k in ("声明", "授权", "承诺", "函", "表", "协议", "书"))


def build_template_blocks(title: str, facts: dict[str, FactView]) -> tuple[list[dict], list[str]]:
    kind = _template_kind(title)
    hint = {"type": "text", "text": f"（按招标文件格式填写：{title}）"}
    if kind == "cover":
        # 导出时封面由文档首页统一生成，章节里的空封面只保留标题，不输出空白页
        return [hint], []
    if kind == "performance":
        return [
            hint,
            {
                "type": "text",
                "text": "本章表格根据投标人资料中的类似项目业绩自动生成，导出前请核对项目名称、合同金额、完成时间与证明材料。",
            },
        ], ["业绩一览表需在投标人资料中维护类似项目业绩"]
    if kind == "personnel":
        return [
            hint,
            {
                "type": "text",
                "text": "本章表格根据投标人资料中的拟投入人员自动生成，导出前请核对姓名、拟任岗位、证书编号与有效期。",
            },
        ], ["人员配备表需在投标人资料中维护拟投入人员"]
    if kind == "qualification":
        # 证照/资格审查章必须放真实证明材料；不要拿项目名称等台账字段冒充证明内容
        return [
            {"type": "text", "text": f"【此处插入：{title}原件扫描件】"},
            {
                "type": "text",
                "text": "说明：该章为证照/证明材料类章节，请插入真实有效的扫描件，并核对单位名称、有效期与招标文件要求一致。",
            },
        ], [f"{title}需人工插入证明材料扫描件"]

    if kind in ("quote", "quote_detail"):
        missing = 0
        for key in ("project_name", "project_code", "price_cap", "duration"):
            if _fact_text(facts, key).startswith("【待填写"):
                missing += 1
        blocks: list[dict] = [hint]
        if kind == "quote_detail":
            blocks.append(
                {
                    "type": "text",
                    "text": "说明：本表按费用大类汇总报价；详细物资品名、规格、数量、单价可另附分项明细清单。",
                }
            )
            rows = [
                ["序号", "费用项目", "服务内容", "金额（元）", "备注"],
                ["1", "物资采购费", "普惠物资采购、定制与分装", "【待填写：物资采购费】", "含税"],
                ["2", "仓储与配送费", "十期活动储备、调配及配送", "【待填写：仓储与配送费】", "含税"],
                ["3", "售后服务费", "回访、补发换发及应急保障", "【待填写：售后服务费】", "含税"],
                ["4", "其他费用", "如无其他费用可填“0”", "【待填写：其他费用】", "含税"],
                ["合计", "", "", "【待填写：投标总报价（小写）】", ""],
            ]
        else:
            rows = [["项目", "内容"]]
            for key, label in (
                ("project_name", "项目名称"),
                ("project_code", "项目编号"),
                ("price_cap", "最高投标限价"),
            ):
                rows.append([label, _fact_text(facts, key)])
            rows.extend(
                [
                    ["投标总报价（小写）", "【待填写：投标总报价（小写）】"],
                    ["投标总报价（大写）", "【待填写：投标总报价（大写）】"],
                    ["工期/服务期", _fact_text(facts, "duration")],
                    [
                        "报价说明",
                        "本报价为完成招标文件全部服务内容的含税总价，已包含人工、物资、配送、税费等全部费用。",
                    ],
                ]
            )
        blocks.append({"type": "table", "rows": rows})
        if _needs_signature(title):
            blocks += [
                {"type": "text", "text": "投标人（盖章）：【待填写：单位名称及公章】"},
                {"type": "text", "text": "法定代表人或授权代表（签字）：【待填写：签字】"},
                {"type": "text", "text": "日期：【待填写：日期】"},
            ]
        warnings = [f"模板章缺 {missing} 个台账字段"] if missing else []
        return blocks, warnings

    rows = [["项目", "内容"]]
    missing = 0
    lines: list[str] = []
    for key in _fields_for(title):
        value = _fact_text(facts, key)
        if value.startswith("【待填写"):
            missing += 1
        label = _LABELS.get(key, key)
        lines.append(f"{label}：{value}")
    blocks = [hint, *[{"type": "text", "text": line} for line in lines]]
    if _needs_signature(title):
        blocks += [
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

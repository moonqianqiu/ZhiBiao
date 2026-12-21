"""技术参数自动提取与对照表生成用例（不访问网络）。"""

from __future__ import annotations

from app.services import tech_params


class FakeLLM:
    def __init__(self, data):
        self.data = data
        self.calls: list[str] = []

    def call_json(self, system: str, user: str, max_tokens=None):
        self.calls.append(user)
        return self.data


def _parsed() -> dict:
    return {
        "page_count": 8,
        "toc_pages": [1],
        "sections": [
            {"title": "第一章 招标公告", "start_page": 1, "end_page": 1},
            {"title": "第五章 采购内容及相关服务要求", "start_page": 2, "end_page": 3},
            {"title": "第五章 采购内容及相关服务要求", "start_page": 6, "end_page": 7},
            {"title": "第六章 评标办法", "start_page": 4, "end_page": 5},
            {"title": "第七章 技术标准和要求", "start_page": 8, "end_page": 8},
        ],
        "pages": [
            {"page_no": 1, "text": "目录......资格要求......"},
            {"page_no": 2, "text": "一、采购内容\n1、双面复膜编织布\n参数要求：单位质量≥120g/m²"},
            {"page_no": 3, "text": "宽幅≥500cm；拉断力≥650N"},
            {"page_no": 4, "text": "第六章 评标办法"},
            {"page_no": 5, "text": "评分标准"},
            {"page_no": 6, "text": "一、采购内容（重复印刷）"},
            {"page_no": 7, "text": "重复章节内容"},
            {"page_no": 8, "text": "技术标准引用国家规范"},
        ],
    }


def test_pick_procurement_pages_dedupes_duplicate_chapters() -> None:
    pages = tech_params.pick_procurement_pages(_parsed())
    assert pages == [2, 3, 8]


def test_extract_tech_params_cleans_and_defaults_rows() -> None:
    parsed = _parsed()
    llm = FakeLLM(
        {
            "items": [
                {
                    "item": "双面复膜编织布—单位质量",
                    "required": "≥120g/m²",
                    "offered": "",
                    "deviation": "none",
                    "page": 2,
                },
                {
                    "item": "双面复膜编织布—单位质量",
                    "required": "≥120g/m²",
                    "offered": "满足：≥120g/m²",
                    "deviation": "none",
                    "page": 2,
                },
                {
                    "item": "双面复膜编织布—宽幅",
                    "required": "≥500cm",
                    "offered": "满足：≥500cm",
                    "deviation": "无偏离",
                    "page": 3,
                },
                {
                    "item": "服务要求—运输响应时限",
                    "required": "按投标承诺执行",
                    "offered": "满足：按投标承诺执行",
                    "deviation": "none",
                    "page": 3,
                },
            ]
        }
    )

    result = tech_params.extract_tech_params(parsed, llm, cfg=object(), profile={"industry": "制造业"})

    assert result["pages"] == [2, 3, 8]
    assert len(result["items"]) == 2
    first = result["items"][0]
    assert first["offered"] == "满足：≥120g/m²"
    assert first["deviation"] == "none"
    assert first["page"] == 2
    assert first["source"] == "default"
    assert first["needs_actual_value"] is True
    assert result["warnings"] == []


def test_extract_tech_params_matches_product_specs_and_flags_pending() -> None:
    llm = FakeLLM(
        {
            "items": [
                {
                    "item": "双面复膜编织布—单位质量",
                    "required": "≥120g/m²",
                    "offered": "",
                    "deviation": "none",
                    "page": 2,
                },
                {
                    "item": "双面复膜编织布—幅宽",
                    "required": "≥500cm",
                    "offered": "满足：≥500cm",
                    "deviation": "none",
                    "page": 3,
                },
                {
                    "item": "双面复膜编织布—厚度",
                    "required": "≥0.5mm",
                    "offered": "满足：≥0.5mm",
                    "deviation": "none",
                    "page": 3,
                },
                {
                    "item": "服务要求—质保期",
                    "required": "不少于3年",
                    "offered": "满足：不少于3年",
                    "deviation": "none",
                    "page": 3,
                },
            ]
        }
    )
    profile = {
        "industry": "制造业",
        "product_specs": [
            {
                "product": "双面复膜编织布",
                "model": "BM-500",
                "param": "单位质量",
                "value": "130",
                "unit": "g/m²",
            },
            {
                "product": "双面复膜编织布",
                "model": "BM-500",
                "param": "幅宽",
                "value": "520",
                "unit": "cm",
            },
        ],
    }

    result = tech_params.extract_tech_params(_parsed(), llm, cfg=object(), profile=profile)
    rows = result["items"]
    assert len(rows) == 4

    assert rows[0]["offered"] == "满足：实测 130 g/m²（要求 ≥120g/m²）"
    assert rows[0]["source"] == "profile"
    assert rows[0]["needs_actual_value"] is False
    assert "BM-500" in rows[0]["product_ref"] and "单位质量" in rows[0]["product_ref"]

    assert rows[1]["offered"] == "满足：实测 520 cm（要求 ≥500cm）"
    assert rows[1]["source"] == "profile"
    assert rows[1]["deviation"] == "none"

    assert rows[2]["offered"] == "满足：≥0.5mm"
    assert rows[2]["source"] == "default"
    assert rows[2]["needs_actual_value"] is True

    assert rows[3]["offered"] == "满足：不少于3年"
    assert rows[3]["needs_actual_value"] is False, "质保期等服务描述不标待补实测值"


def test_product_spec_options_filter_and_legacy_tech_rows() -> None:
    specs = tech_params.normalize_product_specs(
        [
            {"product": "编织布", "model": "BM-500", "param": "单位质量", "value": "130", "unit": "g/m²"},
            {"product": "编织布", "model": "BM-500", "param": "幅宽", "value": "520", "unit": "cm"},
            {"product": "储水罐", "model": "T-1", "param": "容量", "value": "10", "unit": "m³"},
            {"product": "", "model": "x", "param": "厚度", "value": "1", "unit": "mm"},
        ]
    )
    assert len(specs) == 3
    options = tech_params.product_options(specs)
    assert [opt["label"] for opt in options] == ["编织布（BM-500）", "储水罐（T-1）"]
    only_tank = tech_params.filter_product_specs(specs, [options[1]["key"]])
    assert [row["product"] for row in only_tank] == ["储水罐"]

    rows = tech_params.normalize_tech_items(
        [
            {"item": "编织布—单位质量", "required": "≥120g/m²", "offered": "满足：≥120g/m²", "deviation": "none"},
            {"item": "服务要求—交货期", "required": "60日历天", "offered": "满足：60日历天", "deviation": "none"},
            {"item": "储水罐—容量", "required": "≥10m³", "offered": "满足：实测 12 m³（要求 ≥10m³）", "deviation": "none"},
        ]
    )
    assert rows[0]["source"] == "default" and rows[0]["needs_actual_value"] is True
    assert rows[1]["needs_actual_value"] is False
    assert rows[2]["source"] == "manual" and rows[2]["needs_actual_value"] is False


def test_extract_tech_params_reports_empty() -> None:
    llm = FakeLLM({"items": []})
    result = tech_params.extract_tech_params(_parsed(), llm, cfg=object())
    assert result["items"] == []
    assert result["warnings"]
    assert "未" in result["warnings"][0]


def test_apply_tech_rows_inserts_table_before_signature_and_replaces_old() -> None:
    gen = {
        "sections": [
            {
                "seq": 13,
                "title": "技术指标偏离表",
                "blocks": [
                    {"type": "text", "text": "（按招标文件格式填写：技术指标偏离表）"},
                    {"type": "text", "text": "项目名称：测试项目"},
                    {"type": "text", "text": "投标人（盖章）：甲公司"},
                    {"type": "text", "text": "法定代表人或授权代表（签字）：张三"},
                ],
                "body": "旧正文",
                "word_count": 3,
            },
            {"seq": 20, "title": "产品技术参数", "blocks": [], "body": ""},
        ]
    }
    rows = [
        {
            "item": "编织布—单位质量",
            "required": "≥120g/m²",
            "offered": "满足：≥120g/m²",
            "deviation": "none",
        }
    ]

    info = tech_params.apply_tech_rows_to_sections(gen, rows)
    assert info == {"seq": 13, "title": "技术指标偏离表", "replaced": True}
    blocks = gen["sections"][0]["blocks"]
    table_pos = next(i for i, b in enumerate(blocks) if b["type"] == "table")
    sign_pos = next(i for i, b in enumerate(blocks) if "投标人（盖章" in b.get("text", ""))
    assert table_pos < sign_pos
    table = blocks[table_pos]["rows"]
    assert table[0] == ["序号", "参数项", "招标要求", "投标响应", "偏离结论"]
    assert table[1] == ["1", "编织布—单位质量", "≥120g/m²", "满足：≥120g/m²", "无偏离"]
    assert "编织布—单位质量" in gen["sections"][0]["body"]
    assert gen["sections"][0]["word_count"] == len(gen["sections"][0]["body"])

    rows[0]["offered"] = "满足：≥130g/m²"
    tech_params.apply_tech_rows_to_sections(gen, rows)
    tables = [b for b in gen["sections"][0]["blocks"] if b["type"] == "table"]
    assert len(tables) == 1
    assert tables[0]["rows"][1][3] == "满足：≥130g/m²"
    assert sum(1 for b in gen["sections"][0]["blocks"] if b.get("text", "").startswith("投标人（盖章")) == 1
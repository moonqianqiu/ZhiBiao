"""投标人资料 → 建议值：关键词匹配、置信度与签字提示。"""

from __future__ import annotations

from datetime import date

from app.services.fill import match_field, suggest
from app.services.placeholders import Placeholder


def _item(snippet: str, pattern: str = "____") -> Placeholder:
    return Placeholder(
        section_id=1,
        seq=1,
        title="投标函",
        pattern=pattern,
        location="段落 1",
        snippet=snippet,
        block_index=0,
    )


def test_match_field_prefers_longest_keyword() -> None:
    assert match_field("投标人名称（加盖公章）") == ("company_name", "投标人名称")
    assert match_field("统一社会信用代码：____") == ("credit_code", "统一社会信用代码")
    assert match_field("这里没有字段") == (None, None)


def test_match_field_supports_expanded_profile_and_facts() -> None:
    assert match_field("授权代表：____") == ("authorized_rep", "授权代表")
    assert match_field("办公地址：____") == ("office_address", "办公地址")
    assert match_field("资质证书编号：____") == ("qualification_no", "资质证书编号")
    assert match_field("计划工期：____") == ("duration", "计划工期")
    assert match_field("质量标准：____") == ("quality_standard", "质量标准")


def test_suggest_marks_source_and_extended_confidence() -> None:
    profile = {
        "authorized_rep": "李四",
        "qualification_no": "D31101TEST",
        "company_name": "示例科技有限公司",
    }
    facts = {"duration": "218 日历天", "scope": "施工图纸及工程量清单范围内的全部内容"}
    items = [
        _item("授权代表：____"),
        _item("资质证书编号：____"),
        _item("工期：____"),
        _item("招标范围：____"),
        _item("投标人名称：____"),
    ]

    got = {s["field"]: s for s in suggest(items, profile, facts, today=date(2026, 12, 9))}

    assert got["authorized_rep"]["value"] == "李四"
    assert got["authorized_rep"]["source"] == "bidder"
    assert got["authorized_rep"]["source_label"] == "投标人资料"
    assert got["authorized_rep"]["confidence"] == "high"
    assert got["qualification_no"]["value"] == "D31101TEST"
    assert got["duration"]["value"] == "218 日历天"
    assert got["duration"]["source"] == "tender"
    assert got["duration"]["source_label"] == "招标文件台账"
    assert got["duration"]["confidence"] == "high"
    assert got["scope"]["confidence"] == "medium"
    assert got["company_name"]["confidence"] == "high"


def test_suggest_uses_profile_and_facts() -> None:
    profile = {"company_name": "示例科技有限公司", "legal_rep": "张三", "address": "北京市海淀区"}
    facts = {"project_name": "普惠活动", "project_code": "HC-2026-01"}
    items = [
        _item("投标人名称：____"),
        _item("法定代表人（签字）：____"),
        _item("项目名称：____"),
        _item("项目编号：____"),
        _item("日期：____"),
        _item("地址：____"),
    ]

    got = suggest(items, profile, facts, today=date(2026, 12, 9))
    by_field = {s["field"]: s for s in got}

    assert by_field["company_name"]["value"] == "示例科技有限公司"
    assert by_field["company_name"]["confidence"] == "high"
    assert "盖章或签字" in by_field["legal_rep"]["note"]
    assert by_field["project_name"]["value"] == "普惠活动"
    assert by_field["project_code"]["value"] == "HC-2026-01"
    assert by_field["date"]["value"] == "2026-12-09"
    assert by_field["date"]["confidence"] == "low"
    assert by_field["address"]["confidence"] == "medium"


def test_suggest_skips_missing_values() -> None:
    got = suggest([_item("开户银行：____")], profile={}, facts={})
    assert got == []


def test_match_field_at_uses_own_label_and_nearest_keyword() -> None:
    from app.services.fill import match_field_at

    declaration = "本公司参加（单位名称）的（项目名称）采购活动，提供的货物为（标的名称）。"
    assert match_field_at(declaration, "（单位名称）", 0, offset=declaration.index("（单位名称）"))[0] == "tenderer"
    assert match_field_at(declaration, "（项目名称）", 0, offset=declaration.index("（项目名称）"))[0] == "project_name"
    assert match_field_at(declaration, "（标的名称）", 0, offset=declaration.index("（标的名称）"))[0] == "product_name"

    blanks = "从业人员______人，营业收入为______万元，资产总额为______万元。"
    first = blanks.index("______")
    second = blanks.index("______", first + 1)
    third = blanks.index("______", second + 1)
    assert match_field_at(blanks, "______", 0, offset=first)[0] == "employees"
    assert match_field_at(blanks, "______", 0, offset=second)[0] == "annual_revenue"
    assert match_field_at(blanks, "______", 0, offset=third)[0] == "total_assets"


def test_match_field_at_distinguishes_legal_rep_and_authorized_agent() -> None:
    from app.services.fill import match_field_at

    legal = "本人____（姓名）系____（投标人名称）的法定代表人，现委托____（姓名）为我方代理人。"
    assert match_field_at(legal, "____", 0, offset=2)[0] == "legal_rep"
    assert match_field_at(legal, "____", 0, offset=legal.index("现委托") + 3)[0] == "authorized_rep"
    auth = "兹明确授权____为本次投标活动的合法代理人，代表我方处理相关事宜。"
    assert match_field_at(auth, "____", 0, offset=auth.index("____"))[0] == "authorized_rep"
    sign = "法定代表人（单位负责人）（签字或签章）：____"
    assert match_field_at(sign, "____", 0, offset=sign.index("____"))[0] == "legal_rep"
    rep = "法定代表人或授权代表（签字）：____"
    assert match_field_at(rep, "____", 0, offset=rep.index("____"))[0] == "authorized_rep"


def test_suggest_uses_tenderer_for_attendee_and_strips_duplicate_unit() -> None:
    from app.services.fill import suggest

    text = "本公司参加（单位名称）的（项目名称）采购活动，营业收入为______万元，资产总额为______万元。"
    first = text.index("（单位名称）")
    revenue = text.index("______")
    assets = text.index("______", revenue + 1)
    items = [
        Placeholder(
            section_id=1, seq=1, title="声明函", pattern="（单位名称）", location="段落 1",
            snippet=text[max(0, first - 24): first + 30], offset=first, context=text,
        ),
        Placeholder(
            section_id=1, seq=1, title="声明函", pattern="______", location="段落 1",
            snippet="营业收入为______万元", offset=revenue, context=text,
        ),
        Placeholder(
            section_id=1, seq=1, title="声明函", pattern="______", location="段落 1",
            snippet="资产总额为______万元", offset=assets, context=text,
        ),
    ]
    got = suggest(
        items,
        profile={"annual_revenue": "2800 万元", "total_assets": "1950万元"},
        facts={"tenderer": "某总工会", "project_name": "某普惠活动"},
    )
    assert [(s["field"], s["value"]) for s in got] == [
        ("tenderer", "某总工会"),
        ("annual_revenue", "2800"),
        ("total_assets", "1950"),
    ]


def test_suggest_formats_quote_total_and_items() -> None:
    from app.services.fill import cny_upper, suggest
    from app.rules._text import parse_money

    assert cny_upper(parse_money("286 万元")) == "贰佰捌拾陆万元整"
    items = [
        _item("【待填写：投标总报价（小写）】", "【待填写：投标总报价（小写）】"),
        _item("【待填写：投标总报价（大写）】", "【待填写：投标总报价（大写）】"),
        _item("【待填写：物资采购费】", "【待填写：物资采购费】"),
        _item("【待填写：仓储与配送费】", "【待填写：仓储与配送费】"),
    ]
    got = suggest(
        items,
        profile={},
        facts={},
        quote={
            "total": "2860000",
            "items": ["物资采购费 2400000", "仓储与配送费 300000", "售后服务费 100000", "其他费用 60000"],
        },
    )
    by_snippet = {s["snippet"]: s for s in got}
    lower = by_snippet["【待填写：投标总报价（小写）】"]
    upper = by_snippet["【待填写：投标总报价（大写）】"]
    assert lower["field"] == "bid_total" and lower["value"] == "¥2,860,000.00"
    assert upper["value"] == "人民币贰佰捌拾陆万元整"
    assert lower["source"] == "quote" and lower["source_label"] == "报价录入"
    assert by_snippet["【待填写：物资采购费】"]["value"] == "2,400,000.00"
    assert by_snippet["【待填写：仓储与配送费】"]["value"] == "300,000.00"


def test_apply_declaration_choices_checks_not_belong_and_drops_claim_continuation() -> None:
    from app.services.fill import apply_declaration_choices

    blocks = [
        {"type": "text", "text": "本单位（请进行选择）："},
        {"type": "text", "text": "□不属于符合条件的残疾人福利性单位。"},
        {"type": "text", "text": "□属于符合条件的残疾人福利性单位，且本单位参加______单位的______项目"},
        {"type": "text", "text": "采购活动提供本单位制造的货物，或者提供其他残疾人福利性单位制造的货物。"},
        {"type": "text", "text": "本单位对上述声明的真实性负责。"},
    ]
    got, changed = apply_declaration_choices(
        blocks,
        {"disabled_welfare_unit": "否"},
        {"tenderer": "某总工会", "project_name": "某项目"},
    )
    texts = [b["text"] for b in got]
    assert changed > 0
    assert texts[1] == "☑不属于符合条件的残疾人福利性单位。"
    assert texts[2] == "□属于符合条件的残疾人福利性单位（本项目不适用）。"
    assert texts[3] == "本单位对上述声明的真实性负责。"

    yes, yes_changed = apply_declaration_choices(
        blocks,
        {"disabled_welfare_unit": "是"},
        {"tenderer": "某总工会", "project_name": "某项目"},
    )
    yes_text = yes[2]["text"]
    assert yes_changed > 0
    assert yes_text.startswith("☑属于符合条件的残疾人福利性单位")
    assert "某总工会单位" in yes_text and "的某项目项目" in yes_text


def test_merged_enterprise_type_placeholder_is_detected_and_suggested() -> None:
    from types import SimpleNamespace

    from app.generation.blocks import tidy_quoted_blocks
    from app.services import fill
    from app.services.placeholders import find_placeholders

    blocks = tidy_quoted_blocks(
        [
            {"type": "text", "text": "资产总额为______万元"},
            {"type": "text", "text": "属于（中型企业、小型企业、微型企业）；"},
        ]
    )
    section = SimpleNamespace(
        id=1,
        seq=1,
        title="中小企业声明函",
        blocks=blocks,
        version=1,
    )
    placeholders = find_placeholders([section])
    got = fill.suggest(
        placeholders,
        {"small_enterprise_type": "小型企业"},
        {},
    )
    target = next(item for item in got if "中型企业" in item["pattern"])
    assert target["field"] == "small_enterprise_type"
    assert target["value"] == "小型企业"
    assert target["confidence"] == "high"

def test_apply_declaration_choices_single_affirmative_template() -> None:
    from app.services.fill import apply_declaration_choices

    blocks = [
        {"type": "text", "text": "格式五：残疾人福利性单位证明文件"},
        {"type": "text", "text": "残疾人福利性单位声明函"},
        {"type": "text", "text": "本单位郑重声明，根据《财政部民政部中国残疾人联合会关于促进残疾人就业政府采购政策的通知》（财库〔2017〕141 号）的规定，本单位为符合条件"},
        {"type": "text", "text": "的残疾人福利性单位，且本单位参加______单位的______项目采购活动提供本单位制造的货物。"},
        {"type": "text", "text": "本单位对上述声明的真实性负责。"},
        {"type": "text", "text": "单位名称（加盖电子公章）：北京示例环境科技有限公司"},
        {"type": "text", "text": "日期：2026年12月21日"},
        {"type": "text", "text": "备注：若有此情形则提供此声明，若无则备注“无此情形”，并按格式要求加盖电子公章。"},
    ]
    facts = {"tenderer": "云南省应急管理厅", "project_name": "防汛抗旱物资采购项目"}
    got, changed = apply_declaration_choices(blocks, {"disabled_welfare_unit": "否"}, facts)
    texts = [b["text"] for b in got]
    assert changed > 0
    assert "无此情形。" in texts
    assert not any("郑重声明" in t for t in texts)
    assert any("北京示例环境科技有限公司" in t for t in texts)
    assert any(t.startswith("日期：") for t in texts)
    assert not any("____" in t or "______" in t for t in texts)

    yes, yes_changed = apply_declaration_choices(blocks, {"disabled_welfare_unit": "是"}, facts)
    joined = "\n".join(b["text"] for b in yes)
    assert yes_changed > 0
    assert "云南省应急管理厅单位" in joined
    assert "的防汛抗旱物资采购项目项目" in joined
    assert "______" not in joined


def test_fill_form_prompts_fills_blank_bid_price_pair_from_quote() -> None:
    from app.services.fill import fill_form_prompts

    blocks = [
        {
            "type": "text",
            "text": "我方投标价为人民币（大写）：；（小写）：\n我方愿意按照采购文件规定提供货物。",
        }
    ]
    filled, n = fill_form_prompts(blocks, {}, {}, quote={"total": "598000"})
    text = filled[0]["text"]
    assert n == 1
    assert "人民币（大写）：人民币伍拾玖万捌仟元整；（小写）：¥598,000.00" in text
    # 已有金额时不覆盖投标人手填值
    existing = [{"type": "text", "text": "投标价（大写）：人民币壹万元整；（小写）：¥10,000.00"}]
    kept, _ = fill_form_prompts(existing, {}, {}, quote={"total": "598000"})
    assert kept[0]["text"] == existing[0]["text"]


def test_fill_form_prompts_backfills_quoted_form_hints_and_prison_declaration() -> None:
    from app.services.fill import apply_declaration_choices, fill_form_prompts

    profile = {
        "company_name": "北京示例环境科技有限公司",
        "legal_rep": "张三",
        "authorized_rep": "李四",
        "authorized_rep_title": "商务经理",
        "legal_rep_id_no": "11010819800101TEST",
        "legal_rep_phone": "13800000001",
        "employees": "86",
        "annual_revenue": "2800 万元",
        "total_assets": "1950 万元",
        "disabled_welfare_unit": "否",
    }
    facts = {
        "project_name": "吴忠市公安局2026年机关服装采购项目",
        "project_code": "2026NCZ(WZ)002976",
        "tenderer": "吴忠市公安局",
        "agency": "宁夏博信天诚项目管理有限公司",
    }
    blocks = [
        {"type": "text", "text": "致：（采购人/采购代理机构名称）"},
        {"type": "text", "text": "我自愿参加（项目名称、采购计划编号）的投标。"},
        {"type": "text", "text": "李四（商务经理）为我方就（采购项目名称）项目投标。"},
        {"type": "text", "text": "本授权书于年月日签字生效，特此声明。"},
        {"type": "text", "text": "（姓名）现任（投标供应商名称）、（担任）职务，为法定代表人。"},
        {"type": "text", "text": "本授权书声明：（投标供应商名称）的（法人代表姓名、职务）授权（被授权人的姓名、职务）。"},
        {"type": "text", "text": "法定代表人身份证号：（标签化）"},
        {"type": "text", "text": "投标供应商名称：（电子签章）"},
        {"type": "text", "text": "从业人员（）人，营业收入为（）万元，资产总额为（）万元，属于小型企业；"},
        {"type": "text", "text": "就本项目、（标段）项目投标。"},
        {"type": "text", "text": "本单位郑重声明，本单位为符合条件的监狱企业，参加单位的______项目采购活动。"},
        {"type": "text", "text": "投标供应商名称：（电子签章）"},
        {"type": "text", "text": "法定代表人或委托代理人(签字或签章)：张三"},
        {"type": "text", "text": "日期：2026年12月21日"},
    ]
    filled, n = fill_form_prompts(blocks, profile, facts)
    text = "\n".join(b["text"] for b in filled)
    assert n > 0
    assert "致：吴忠市公安局" in text
    assert "（项目名称、采购计划编号）" not in text
    assert "（采购计划编号：2026NCZ(WZ)002976）" in text
    assert "为我方就吴忠市公安局2026年机关服装采购项目项目投标" not in text
    assert "为我方就吴忠市公安局2026年机关服装采购项目投标" in text
    assert "本授权书于年月日签字生效" not in text
    assert "张三现任北京示例环境科技有限公司法定代表人" in text and "法定代表人，为法定代表人" not in text
    assert "北京示例环境科技有限公司的张三（法定代表人）授权李四（商务经理）" in text
    assert "法定代表人身份证号：11010819800101TEST" in text
    assert "投标供应商名称：北京示例环境科技有限公司（电子签章）" in text
    assert "从业人员（86）人" in text and "营业收入为（2800）万元" in text
    assert "（标段）" not in text and "本项目项目" not in text and "本项目投标" in text
    cleaned, changed = apply_declaration_choices(filled, profile, facts)
    final = "\n".join(str(b.get("text") or "") for b in cleaned)
    assert changed == 1
    assert "无此情形。" in final
    assert "本单位为符合条件的监狱企业" not in final
    assert "投标供应商名称：北京示例环境科技有限公司（电子签章）" in final



def test_suggest_does_not_fill_tenderer_into_hour_quantity_slot() -> None:
    from app.services.fill import suggest
    from app.services.placeholders import find_placeholders
    from app.core.models import Section

    sec = Section(
        id=1,
        tender_id=1,
        seq=25,
        title="包装运输与验收",
        body="我公司承诺在收到通知后【待填写】小时内启动发运。",
        blocks=[{"type": "text", "text": "我公司承诺在收到通知后【待填写】小时内启动发运。"}],
    )
    items = find_placeholders([sec], patterns=["【待填写】"])
    out = suggest(items, {}, {"tenderer": "云南省应急管理厅"})
    assert out == []

from __future__ import annotations

from app.outline.forms import FormItem, derive_required_forms, expand_subforms, is_container, strategy_for_form


def test_keeps_forms_and_numbered_items() -> None:
    entries = [
        FormItem(title="投标文件组成与顺序", page=180),
        FormItem(title="投标文件份数", page=181),
        FormItem(title="实质性格式要求", page=182),
        FormItem(title="投标文件（资格证明文件）封面", page=183),
        FormItem(title="1-1 营业执照等证明文件", page=184),
        FormItem(title="2-2 其它落实政府采购政策的资格要求（如有）", page=186),
        FormItem(title="授权委托书", page=188),
        FormItem(title="开标一览表", page=189),
    ]
    picked = [f.title for f in derive_required_forms(entries)]
    assert picked == [
        "投标文件（资格证明文件）封面",
        "1-1 营业执照等证明文件",
        "授权委托书",
        "开标一览表",
    ]


def test_dedupes_same_title_and_keeps_page() -> None:
    picked = derive_required_forms(
        [FormItem(title="投标函", page=183), FormItem(title="投标函 ", page=200)]
    )
    assert len(picked) == 1
    assert picked[0].page == 183


def test_dedupes_with_serial_prefix() -> None:
    picked = derive_required_forms(
        [
            FormItem(title="2-1 中小企业证明文件（如有）", page=47),
            FormItem(title="中小企业证明文件（如有）", page=52),
        ]
    )
    assert len(picked) == 1  # 同一条表，只是清单里重复列了一次
    assert picked[0].page == 47


def test_dedupes_multi_lot_labeled_and_cover_format_titles() -> None:
    """多标段招标每个标段各列一遍格式清单：前缀「格式X：」「附件X：」与末尾「格式」不能造成重复章节。"""
    entries = [
        FormItem(title="投标文件封面格式", page=52),
        FormItem(title="格式一：开标（唱标）一览表", page=68),
        FormItem(title="格式一：投标函", page=57),
        FormItem(title="授权委托书", page=162),
        FormItem(title="格式三：授权委托书", page=59),
        FormItem(title="投标文件封面", page=260),
        FormItem(title="开标（唱标）一览表", page=171),
        FormItem(title="附件12:参与评审打分的证书（证件）一览表", page=114),
        FormItem(title="附件13:参与评审打分的合同业绩一览表", page=116),
    ]
    picked = [f.title for f in derive_required_forms(entries)]
    assert picked == [
        "投标文件封面格式",
        "格式一：开标（唱标）一览表",
        "格式一：投标函",
        "授权委托书",
        "附件12:参与评审打分的证书（证件）一览表",
        "附件13:参与评审打分的合同业绩一览表",
    ]


def test_dedupes_same_form_with_and_without_trailing_note() -> None:
    picked = derive_required_forms(
        [
            FormItem(title="格式四：中小企业声明函（货物）", page=60),
            FormItem(title="格式四：中小企业声明函", page=163),
        ]
    )
    assert len(picked) == 1
    assert picked[0].page == 60


def test_empty_input_returns_empty() -> None:
    assert derive_required_forms([]) == []


def test_chinese_serial_prefix_dedupes() -> None:
    picked = derive_required_forms(
        [FormItem(title="一、投标函及投标函附录", page=183), FormItem(title="投标函及投标函附录", page=200)]
    )
    assert len(picked) == 1


def test_container_detected_for_parent_heading() -> None:
    titles = ["一、投标函及投标函附录", "（一）投标函", "（二）投标函附录"]
    assert is_container(titles[0], titles)
    assert not is_container(titles[1], titles)


def test_keeps_engineering_list_drawing_scan_and_plan_forms() -> None:
    entries = [
        FormItem(title="已标价工程量清单", page=189),
        FormItem(title="计划开工日期、完工日期和施工进度网络图", page=194),
        FormItem(title="附件五：施工总平面图", page=195),
        FormItem(title="项目实施方案", page=104),
        FormItem(title="附件12-1:参与评审打分的证书（证件）扫描件", page=115),
        FormItem(title="投标文件组成与顺序", page=14),
        FormItem(title="电子投标文件制作工具", page=25),
    ]
    picked = [f.title for f in derive_required_forms(entries)]
    assert picked == [
        "已标价工程量清单",
        "计划开工日期、完工日期和施工进度网络图",
        "附件五：施工总平面图",
        "项目实施方案",
        "附件12-1:参与评审打分的证书（证件）扫描件",
    ]


def test_expands_response_detail_container_into_child_tables() -> None:
    pages = {
        67: "四、评审因素和内容响应详情\n（一）商务要求响应表\n序号 商务条款",
        69: "（二）技术标响应表\n序号 标的名称",
        70: "（三）项目实施方案\n注：按评审因素提供。",
        71: "（八）节能、环保产品明细表\n节能产品明细表",
        73: "（九）其他评审因素内容",
        74: "五、资格证明文件",
    }
    entries = [
        FormItem(title="四、评审因素和内容响应详情", page=67),
        FormItem(title="五、资格证明文件", page=74),
    ]
    got = expand_subforms(entries, pages)
    assert [(f.title, f.page) for f in got] == [
        ("商务要求响应表", 67),
        ("技术标响应表", 69),
        ("节能、环保产品明细表", 71),
        ("五、资格证明文件", 74),
    ]


def test_quoted_vs_template_strategy() -> None:
    assert strategy_for_form("（一）投标函") == "quoted"
    assert strategy_for_form("授权委托书") == "quoted"
    assert strategy_for_form("开标一览表") == "template"
    assert strategy_for_form("投标文件（资格证明文件）封面") == "template"


def test_keeps_form_tables_endings_and_drops_requirement_clauses() -> None:
    entries = [
        FormItem(title="服务要求响应与偏差表", page=105),
        FormItem(title="商务要求响应与偏差表", page=106),
        FormItem(title="项目负责人（项目经理）简历表", page=107),
        FormItem(title="拟投入本项目人员表", page=108),
        FormItem(title="报价明细表", page=109),
        FormItem(title="法定代表人授权书", page=110),
        FormItem(title="报名资料要求", page=111),
        FormItem(title="实质性格式要求", page=112),
        FormItem(title="2-2 其它落实政府采购政策的资格要求（如有）", page=113),
    ]
    picked = [f.title for f in derive_required_forms(entries)]
    assert picked == [
        "服务要求响应与偏差表",
        "商务要求响应与偏差表",
        "项目负责人（项目经理）简历表",
        "拟投入本项目人员表",
        "报价明细表",
        "法定代表人授权书",
    ]
    assert strategy_for_form("法定代表人授权书") == "quoted"
    assert strategy_for_form("法定代表人授权委托书") == "quoted"
    assert strategy_for_form("服务要求响应与偏差表") == "template"
    # 格式章里注明“自行编制/无固定格式”的方案类章节不能当固定表单照录或生成空模板
    assert strategy_for_form("项目实施方案", "需根据采购内容及评审因素提供，无固定格式") == "llm"
    assert strategy_for_form("质保措施及承诺") == "llm"
    assert strategy_for_form("应急预案") == "llm"
    assert strategy_for_form("投标函", "实质性格式，不得修改") == "quoted"


def test_keeps_self_drafted_narrative_chapters_from_format_section() -> None:
    entries = [
        FormItem(title="项目实施方案", page=70, requirement="需根据采购内容及评审因素提供，无固定格式"),
        FormItem(title="质保措施及承诺", page=70, requirement="需根据采购内容及评审因素提供，无固定格式"),
        FormItem(title="应急预案", page=70, requirement="需根据采购内容及评审因素提供，无固定格式"),
        FormItem(title="投标文件份数", page=20),
    ]
    picked = [f.title for f in derive_required_forms(entries)]
    assert picked == ["项目实施方案", "质保措施及承诺", "应急预案"]

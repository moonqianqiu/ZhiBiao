from __future__ import annotations

from app.outline.forms import FormItem, derive_required_forms, is_container, strategy_for_form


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

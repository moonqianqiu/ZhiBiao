"""读标自检扫描器：纯函数，不碰库。"""

from __future__ import annotations

from app.selfcheck import scan_pages


def _keys(result) -> set[str]:
    return {f.key for f in result.findings}


def test_price_cap_two_amounts_is_reported() -> None:
    pages = [
        (5, "最高投标限价：人民币 3,333,709.29 元，超过者按废标处理。"),
        (12, "本次招标最高投标限价为 350 万元，投标报价不得超过。"),
    ]
    result = scan_pages(pages)
    assert "price_cap" in _keys(result)
    finding = next(f for f in result.findings if f.key == "price_cap")
    assert len(finding.items) == 2
    assert {i.page for i in finding.items} == {5, 12}


def test_same_amount_written_differently_is_not_a_conflict() -> None:
    pages = [
        (5, "最高投标限价：3,333,709.29 元。"),
        (12, "最高投标限价 3333709.29 元，超出即为无效投标。"),
    ]
    assert "price_cap" not in _keys(scan_pages(pages))


def test_duration_normalized_before_comparing() -> None:
    same = [
        (8, "工期：90 日历天。"),
        (20, "计划工期 3 个月，具体以合同为准。"),
    ]
    assert "duration" not in _keys(scan_pages(same))

    diff = [
        (8, "工期：90 日历天。"),
        (20, "工期：120 日历天，逾期按日扣款。"),
    ]
    assert "duration" in _keys(scan_pages(diff))


def test_deadline_two_times_is_reported() -> None:
    pages = [
        (6, "投标截止时间：2026 年 5 月 20 日 9:30。"),
        (31, "投标文件递交截止时间为 2026 年 5 月 21 日 9:30。"),
    ]
    result = scan_pages(pages)
    assert "deadline" in _keys(result)
    finding = next(f for f in result.findings if f.key == "deadline")
    assert len(finding.items) == 2


def test_project_name_two_writings_is_reported() -> None:
    pages = [
        (1, "项目名称：经开区职工会员普惠活动采购项目"),
        (9, "项目名称：经济技术开发区职工普惠活动服务项目"),
    ]
    assert "project_name" in _keys(scan_pages(pages))


def test_unrelated_numbers_are_ignored() -> None:
    """同一页有一堆无关数字，不能被当成报价或工期。"""
    pages = [
        (3, "本项目共 3 个标段，投标人可同时投 2 个，保证金 50000 元。邮编 100000。"),
    ]
    result = scan_pages(pages)
    assert result.findings == []


def test_clean_document_has_no_findings() -> None:
    pages = [
        (1, "项目名称：某某供水工程"),
        (2, "最高投标限价：3,333,709.29 元。"),
        (2, "工期：180 日历天。"),
        (3, "投标截止时间：2026 年 6 月 1 日 9:30。"),
    ]
    assert scan_pages(pages).findings == []


def test_checked_pages_counts_input() -> None:
    assert scan_pages([(1, "无关内容"), (2, "无关内容")]).checked_pages == 2


def test_budget_and_price_cap_are_separate_fields() -> None:
    # 预算 1744 万、最高限价 1709 万是常见合法组合，不能当成"最高投标限价出现 2 个不同数额"
    pages = [(13, "预算金额：17442944.88元最高限价：17094085.98元。")]
    result = scan_pages(pages)
    assert "price_cap" not in _keys(result)
    assert "budget" not in _keys(result)
    assert result.hits["price_cap"] == 1
    assert result.hits["budget"] == 1


def test_budget_conflict_with_itself_is_still_reported() -> None:
    pages = [(2, "预算金额：100 万元。"), (20, "预算金额：120 万元。")]
    result = scan_pages(pages)
    assert "budget" in _keys(result)
    assert "price_cap" not in _keys(result)


def test_project_name_stops_at_clause_number_and_table_headers() -> None:
    pages = [
        (5, "项目名称：偃师区智慧城管建设项目信息化服务"),
        (17, "1.1.4项目名称：偃师区智慧城管建设项目信息化服务1.1.5落实政府采购政策要求1、本项目支持中小企业"),
        (96, "附件5:开标一览表分包编号：项目名称：标题内容投标总报价服务地点质保期质量要求是否响应"),
        (116, "参与评审打分的合同业绩一览表序号项目名称采购单位（甲方）名称合同金额（元）签订时间"),
    ]
    assert "project_name" not in _keys(scan_pages(pages))


def test_project_name_unrelated_clause_is_not_a_name() -> None:
    pages = [
        (12, "项目名称：2026省级防汛抗旱物资采购项目"),
        (92, "出现与本标段无关的其他项目名称、地点、设备类别或采购人信息"),
    ]
    assert "project_name" not in _keys(scan_pages(pages))


def test_multi_lot_limits_and_deposits_are_not_conflicts() -> None:
    # 多标段项目：总最高限价 1900 万、各标段分别设限价与保证金，是正常口径而不是"前后矛盾"
    pages = [
        (7, "4.预算金额：1900万元。5.最高限价：1900万元；其中：一标段：427.70万元；二标段：536.80万元；三标段：577.50万元；四标段：358.00万元。"),
        (12, "1.2.2最高限价一标段：427.70万元。"),
        (115, "1.2.2最高限价二标段：536.80万元。"),
        (220, "1.2.2最高限价三标段：577.50万元。"),
        (322, "1.2.2最高限价四标段：358.00万元。"),
        (15, "3.4.1投标保证金一标段：投标保证金金额：¥40000.00元。"),
        (118, "3.4.1投标保证金二标段：投标保证金金额：¥50000.00元。"),
        (325, "3.4.1投标保证金四标段：投标保证金金额：¥30000.00元。"),
    ]
    result = scan_pages(pages)
    assert "price_cap" not in _keys(result)
    assert "deposit" not in _keys(result)


def test_same_lot_limit_conflict_is_still_reported() -> None:
    pages = [(12, "1.2.2最高限价一标段：427.70万元。"), (14, "最高限价一标段：430万元。")]
    assert "price_cap" in _keys(scan_pages(pages))


def test_threshold_sentence_like_budget_over_10m_is_ignored() -> None:
    pages = [
        (96, "（一）采购预算金额在1000万元以上；"),
        (7, "预算金额：1900万元。"),
    ]
    result = scan_pages(pages)
    assert "price_cap" not in _keys(result)
    assert "budget" not in _keys(result)


def test_multi_lot_deposits_ignore_project_code_before_lot_word() -> None:
    # “玮元-A2026064标段编号：一标段”里的项目编号不能被当成标段号，否则四个标段又被并成一组
    pages = [
        (15, "3.4.1投标保证金一标段：投标保证金金额：¥40000.00元。项目编号：玮元-A2026064标段编号：一标段保证金金额：¥40000.00元。"),
        (118, "3.4.1投标保证金二标段：投标保证金金额：¥50000.00元。项目编号：玮元-A2026064标段编号：二标段保证金金额：¥50000.00元。"),
        (325, "3.4.1投标保证金四标段：投标保证金金额：¥30000.00元。项目编号：玮元-A2026064标段编号：四标段保证金金额：¥30000.00元。"),
    ]
    assert "deposit" not in _keys(scan_pages(pages))


def test_project_name_strips_trailing_list_number_and_contract_clause() -> None:
    pages = [
        (13, "2、项目名称：偃师区智慧城管建设项目信息化服务3、采购方式：公开招标"),
        (46, "1.项目名称：偃师区智慧城管建设项目信息化服务2.合同履行地点：甲方所在地"),
    ]
    assert "project_name" not in _keys(scan_pages(pages))
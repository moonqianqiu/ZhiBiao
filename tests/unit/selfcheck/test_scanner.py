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
"""R23：只有“地名/机构 + 项目/工程”的实体，且不在本项目/业绩白名单里才提示。"""

from __future__ import annotations

from app.rules.catalog.r23_other_project import OtherProjectNameRule
from app.rules.context import CheckContext, FactView, PerformanceView, SectionView


def ctx(body: str, project: str | None = "某县某镇龙潭沟供水工程", perf: list[str] | None = None) -> CheckContext:
    facts = {}
    if project:
        facts["project_name"] = FactView(key="project_name", value=project)
    return CheckContext(
        facts=facts,
        sections=[SectionView(id=1, title="施工方案", body=body)],
        performances=[PerformanceView(name=n) for n in (perf or [])],
    )


rule = OtherProjectNameRule()


def test_other_project_is_flagged() -> None:
    body = "本项目位于某县某镇，施工参照某市某区新华路道路工程的做法。"
    out = rule.evaluate(ctx(body))
    assert out
    assert "新华路道路工程" in out[0].message


def test_own_project_name_is_fine() -> None:
    body = "为确保某县某镇龙潭沟供水工程安全实施，我方按图施工。"
    assert rule.evaluate(ctx(body)) == []


def test_own_project_name_glued_with_leading_verb_is_fine() -> None:
    """地名正则吞进前缀动词（针对/确保/保障偃师区…）时，去掉前缀后命中的是本项目，不能报。"""
    ctx_ = ctx(
        "为确保偃师区智慧城管建设项目顺利实施，针对偃师区智慧城管建设项目制定保障方案，保障偃师区智慧城管建设项目按期交付。",
        project="偃师区智慧城管建设项目信息化服务",
    )
    assert rule.evaluate(ctx_) == []


def test_descriptive_phrase_about_own_project_is_not_flagged() -> None:
    """AI 正文常写“本项目是偃师区…的关键工程”，这是描述句不是别的项目名，不能误报。"""
    ctx_ = ctx(
        "二、项目理解分析。本项目是偃师区城市治理数字化转型的关键工程，旨在实现城市运行“一网统管”。",
        project="偃师区智慧城管建设项目信息化服务",
    )
    assert rule.evaluate(ctx_) == []


def test_real_other_project_in_same_region_still_flagged() -> None:
    ctx_ = ctx(
        "我方曾参与某县某镇污水处理厂工程建设，熟悉当地施工条件。",
        project="某县某镇龙潭沟供水工程",
    )
    out = rule.evaluate(ctx_)
    assert out
    assert "污水处理厂工程" in out[0].message


def test_performance_name_is_whitelisted() -> None:
    body = "我方曾完成某园区职工会员普惠服务项目，金额 126 万元。"
    out = rule.evaluate(ctx(body, perf=["某园区职工会员普惠服务项目"]))
    assert out == []


def test_regulation_phrase_is_ignored() -> None:
    body = "严格执行北京市建设工程施工现场管理有关规定和北京市有关工程建设标准。"
    assert rule.evaluate(ctx(body)) == []


def test_same_project_repeated_once() -> None:
    body = "某县某镇龙潭沟供水工程；本工程位于某县某镇龙潭沟供水工程范围内。" * 3
    assert rule.evaluate(ctx(body)) == []


def test_missing_project_name_is_unknown() -> None:
    out = rule.evaluate(ctx("正文随便写", project=None))
    assert out[0].state == "unverifiable"
    assert "项目名称" in (out[0].reason or "")


def test_performance_section_is_skipped() -> None:
    """业绩章里列历史项目是标准写法，不能判成“抄错项目名”。"""
    body = "2024 年某区总工会职工慰问品采购项目，合同金额 128 万元，已验收。"
    ctx_ = CheckContext(
        facts={"project_name": FactView(key="project_name", value="某县某镇龙潭沟供水工程")},
        sections=[SectionView(id=1, title="第十二章　类似项目业绩", body=body)],
    )
    assert rule.evaluate(ctx_) == []


def test_leading_year_is_trimmed_in_message() -> None:
    out = ctx("2024 年某区总工会职工慰问品采购项目曾被我方转包。")
    got = rule.evaluate(out)
    assert got
    assert "「某区总工会职工慰问品采购项目」" in got[0].message

def test_project_name_with_extra_project_suffix_and_jingkai_prefix_is_not_flagged() -> None:
    """台账名「2026-2027 年经开区职工会员普惠活动」，正文写「经开区职工会员普惠活动项目」不能报。"""
    ctx_ = ctx(
        "围绕经开区职工会员普惠活动项目开展物资采购与配送，服务对象为北京经济技术开发区总工会及代理机构华诚博远工程咨询有限公司。",
        project="2026-2027 年经开区职工会员普惠活动",
    )
    assert rule.evaluate(ctx_) == []


def test_local_service_branch_address_is_not_other_project() -> None:
    """“洛阳市偃师区本地服务网点（项目服务网点…）”是地址描述，不能当成其他项目名。"""
    ctx_ = ctx(
        "我公司已设立河南省洛阳市偃师区本地服务网点（项目服务网点，电话0379-88886699），并配置售后人员12名。",
        project="偃师区智慧城管建设项目信息化服务",
    )
    assert rule.evaluate(ctx_) == []


def test_local_regulation_about_construction_is_not_other_project() -> None:
    """“北京市及密云区关于建设工程文明施工的有关规定”是法规引用，不能当成其他项目名。"""
    ctx_ = ctx(
        "施工期间严格执行北京市及密云区关于建设工程文明施工和扬尘污染防治的有关规定。",
        project="密云区太师屯镇龙潭沟供水工程",
    )
    assert rule.evaluate(ctx_) == []

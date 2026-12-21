"""R02–R23 新增规则的确定性用例。

只测规则本身，不碰数据库与网络；拿不准的场景必须落在 unverifiable。
"""

from __future__ import annotations

from app.rules.base import State
from app.rules.catalog import (
    r02_empty_section,
    r04_project_name,
    r05_project_code,
    r06_bidder_name,
    r07_amount_case,
    r08_duration,
    r09_qualification,
    r10_performance,
    r11_personnel,
    r12_technical_deviation,
    r13_substantive,
    r14_commitment,
    r17_opening_sheet,
    r18_toc_title,
    r19_page_number,
    r20_section_number,
    r21_signature,
    r23_other_project,
)
from app.rules.context import CheckContext, FactView, ScoreItemView, SectionView


def _ctx(**kwargs) -> CheckContext:
    return CheckContext(**kwargs)


def test_r02_short_llm_section() -> None:
    ctx = _ctx(sections=[SectionView(id=1, title="技术方案", body="太短", target_words=1000)])
    assert r02_empty_section.rule.evaluate(ctx)[0].state is State.MUST_FIX


def test_r04_project_name_mismatch() -> None:
    ctx = _ctx(
        facts={"project_name": FactView(key="project_name", value="甲项目")},
        sections=[SectionView(id=1, title="投标函", body="项目名称：乙项目")],
    )
    assert r04_project_name.rule.evaluate(ctx)[0].state is State.MUST_FIX


def test_r05_project_code_missing() -> None:
    ctx = _ctx(
        facts={"project_code": FactView(key="project_code", value="AB-001")},
        sections=[SectionView(id=1, title="投标函", body="本项目招标文件内容。")],
    )
    assert r05_project_code.rule.evaluate(ctx)[0].state is State.MUST_FIX


def test_r05_project_code_placeholder_after_colon_is_ignored() -> None:
    """照录格式里「项目编号：____（标段）的政府采购活动」不含字母数字，不是编号，不能报不一致。"""
    ctx = _ctx(
        facts={"project_code": FactView(key="project_code", value="AB-001")},
        sections=[
            SectionView(
                id=1,
                title="投标函",
                body="项目编号：AB-001\n项目编号：____（标段）的政府采购活动\n项目编号：）（标段）项目的政",
            )
        ],
    )
    assert r05_project_code.rule.evaluate(ctx) == []


def test_r05_no_project_code_in_fact_is_not_applicable() -> None:
    """招标文件本身没有固定项目编号时，本规则不适用，不报无法判定。"""
    ctx = _ctx(sections=[SectionView(id=1, title="投标函", body="项目编号：【待填写：项目编号】")])
    assert r05_project_code.rule.evaluate(ctx) == []


def test_r06_two_bidder_names() -> None:
    ctx = _ctx(
        sections=[
            SectionView(id=1, title="投标函", body="投标人名称：甲公司"),
            SectionView(id=2, title="报价表", body="投标人名称：乙公司"),
        ]
    )
    assert r06_bidder_name.rule.evaluate(ctx)[0].state is State.MUST_FIX


def test_r07_amount_case_mismatch() -> None:
    ctx = _ctx(
        sections=[
            SectionView(
                id=1,
                title="投标函",
                body="人民币（大写）壹拾万元整（小写）¥120000.00 元",
            )
        ]
    )
    assert r07_amount_case.rule.evaluate(ctx)[0].state is State.MUST_FIX


def test_r08_duration_mismatch() -> None:
    ctx = _ctx(
        sections=[
            SectionView(id=1, title="投标函", body="工期 180 日历天。"),
            SectionView(id=2, title="工期计划", body="计划工期 200 日历天。"),
        ]
    )
    assert r08_duration.rule.evaluate(ctx)[0].state is State.MUST_FIX


def test_r09_no_qualification_response() -> None:
    ctx = _ctx(
        facts={"qualification_summary": FactView(key="qualification_summary", value="建筑工程施工总承包三级")},
        sections=[SectionView(id=1, title="技术方案", body="施工部署如下。")],
    )
    assert r09_qualification.rule.evaluate(ctx)[0].state is State.MUST_FIX


def test_r09_non_qualification_clause_is_unverifiable() -> None:
    ctx = _ctx(
        facts={
            "qualification_summary": FactView(
                key="qualification_summary",
                value="投标人必须携带法定代表人授权委托书原件及身份证复印件；不允许分包；投标有效期90日历天",
            )
        },
        sections=[SectionView(id=1, title="技术方案", body="施工部署如下。")],
    )
    assert r09_qualification.rule.evaluate(ctx)[0].state is State.UNVERIFIABLE


def test_r09_general_eligibility_without_grade_is_not_applicable() -> None:
    """货物采购只要求营业执照/财务/社保/中小企业声明函时，没有资质等级要求，不应报无法判定。"""
    ctx = _ctx(
        facts={
            "qualification_summary": FactView(
                key="qualification_summary",
                value="投标人须为中小企业或视同中小企业；须提供《中小企业声明函》；未被列入失信被执行人；对证书、证件真实性负责",
            )
        },
        sections=[SectionView(id=1, title="资格证明文件", body="格式二：资格证明文件")],
    )
    assert r09_qualification.rule.evaluate(ctx) == []


def test_r10_no_performance_section() -> None:
    ctx = _ctx(score_items=[ScoreItemView(id=1, factor="业绩", standard="近三年不少于3个类似业绩")])
    assert r10_performance.rule.evaluate(ctx)[0].state is State.MUST_FIX


def test_r11_no_personnel_section() -> None:
    ctx = _ctx(score_items=[ScoreItemView(id=1, factor="项目经理", standard="具备建造师证书")])
    assert r11_personnel.rule.evaluate(ctx)[0].state is State.MUST_FIX


def test_r12_always_unverifiable() -> None:
    ctx = _ctx(sections=[SectionView(id=1, title="技术参数响应", body="均满足。")])
    assert r12_technical_deviation.rule.evaluate(ctx)[0].state is State.UNVERIFIABLE


def test_r13_missing_substantive_statement() -> None:
    ctx = _ctx(
        reject_items=[{"clause": "未按要求密封"}],
        sections=[SectionView(id=1, title="投标函", body="我方报价如下。")],
    )
    assert r13_substantive.rule.evaluate(ctx)[0].state is State.MUST_FIX


def test_r14_no_commitment() -> None:
    ctx = _ctx(sections=[SectionView(id=1, title="投标函", body="我方报价如下。")])
    assert r14_commitment.rule.evaluate(ctx)[0].state is State.MUST_FIX


def test_r17_missing_opening_sheet() -> None:
    ctx = _ctx(
        required_sections=["开标一览表"],
        sections=[SectionView(id=1, title="投标函", body="我方报价如下。")],
    )
    assert r17_opening_sheet.rule.evaluate(ctx)[0].state is State.MUST_FIX


def test_r17_parenthetical_bid_opening_variant_is_recognized() -> None:
    ctx = _ctx(
        required_sections=["开标（唱标）一览表"],
        sections=[SectionView(id=1, title="开标（唱标）一览表", body="报价如下。")],
    )
    assert r17_opening_sheet.rule.evaluate(ctx) == []


def test_r18_duplicate_titles() -> None:
    ctx = _ctx(
        sections=[
            SectionView(id=1, title="技术方案", body="甲"),
            SectionView(id=2, title="技术方案", body="乙"),
        ]
    )
    assert r18_toc_title.rule.evaluate(ctx)[0].state is State.MUST_FIX


def test_r19_always_unverifiable() -> None:
    assert r19_page_number.rule.evaluate(_ctx())[0].state is State.UNVERIFIABLE


def test_r20_number_gap_when_all_numbered() -> None:
    ctx = _ctx(
        sections=[
            SectionView(id=1, title="一、投标函", body="甲"),
            SectionView(id=2, title="二、授权委托书", body="乙"),
            SectionView(id=3, title="四、报价表", body="丙"),
        ]
    )
    assert r20_section_number.rule.evaluate(ctx)[0].state is State.MUST_FIX


def test_r21_signature_placeholder() -> None:
    ctx = _ctx(sections=[SectionView(id=1, title="封面", body="投标人（盖章）：【待填写：单位名称及公章】")])
    assert r21_signature.rule.evaluate(ctx)[0].state is State.MUST_FIX


def test_r21_signature_empty_label() -> None:
    ctx = _ctx(
        sections=[
            SectionView(id=1, title="法定代表人授权书", body="投标人（企业电子章）："),
            SectionView(id=2, title="授权委托书", body="供应商（电子签章）："),
        ]
    )
    results = r21_signature.rule.evaluate(ctx)
    assert results[0].state is State.MUST_FIX
    assert len(results[0].locations or []) == 2


def test_r21_does_not_match_ordinary_sentence_ending_with_colon() -> None:
    ctx = _ctx(
        sections=[SectionView(id=1, title="投标函", body="据此函，签字代表宣布同意如下：")]
    )
    assert r21_signature.rule.evaluate(ctx) == []


def test_r21_filled_company_name_not_flagged() -> None:
    ctx = _ctx(
        sections=[
            SectionView(id=1, title="投标函", body="投标人全称（加盖电子公章）：北京示例环境科技有限公司")
        ]
    )
    assert r21_signature.rule.evaluate(ctx) == []


def test_r21_seal_on_page_clears_placeholder() -> None:
    """扫描件回填时文字层里盖章位当然还是空的，但页面上有章，就不该报“未落实”。"""
    ctx = _ctx(
        sections=[SectionView(id=1, title="封面", body="投标人（盖章）：____")],
        sealed_section_ids=[1],
    )
    results = r21_signature.rule.evaluate(ctx)
    assert len(results) == 1
    assert results[0].state is State.PASS
    assert "印章" in results[0].message


def test_r21_seal_only_clears_that_chapter() -> None:
    ctx = _ctx(
        sections=[
            SectionView(id=1, title="封面", body="投标人（盖章）：____"),
            SectionView(id=2, title="投标函", body="法定代表人（签字）：____"),
        ],
        sealed_section_ids=[1],
    )
    results = r21_signature.rule.evaluate(ctx)
    assert results[0].state is State.MUST_FIX
    assert len(results[0].locations or []) == 1, "只报没章的那一章"
    assert "1 章页面已检出印章" in results[0].message


def test_r23_always_unverifiable() -> None:
    assert r23_other_project.rule.evaluate(_ctx())[0].state is State.UNVERIFIABLE

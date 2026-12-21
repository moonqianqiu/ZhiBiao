"""R10–R12 接入素材库/技术参数后的确定性用例。"""

from __future__ import annotations

from app.checks.build import build_context
from app.rules.base import State
from app.rules.catalog import r10_performance, r11_personnel, r12_technical_deviation
from app.rules.context import (
    CheckContext,
    PerformanceView,
    PersonView,
    ScoreItemView,
    SectionView,
    TechParamView,
)


def _ctx(**kwargs) -> CheckContext:
    return CheckContext(**kwargs)


PERF_SCORE = [ScoreItemView(id=1, factor="业绩", standard="近三年不少于3个类似业绩")]


def test_r10_short_materials() -> None:
    ctx = _ctx(
        score_items=PERF_SCORE,
        sections=[SectionView(id=1, title="业绩", body="x" * 60)],
        performances=[
            PerformanceView(name="甲项目", proof="合同"),
            PerformanceView(name="乙项目", proof="验收"),
        ],
    )
    assert r10_performance.rule.evaluate(ctx)[0].state is State.MUST_FIX


def test_r10_enough_materials() -> None:
    ctx = _ctx(
        score_items=PERF_SCORE,
        sections=[SectionView(id=1, title="业绩", body="x" * 60)],
        performances=[
            PerformanceView(name="甲项目", proof="合同"),
            PerformanceView(name="乙项目", proof="验收"),
            PerformanceView(name="丙项目", proof="中标通知书"),
        ],
    )
    assert r10_performance.rule.evaluate(ctx) == []


def test_r11_personnel_ok() -> None:
    ctx = _ctx(
        score_items=[ScoreItemView(id=1, factor="项目经理", standard="具备建造师证书")],
        sections=[SectionView(id=1, title="项目管理机构与人员", body="x" * 60)],
        personnel=[
            PersonView(name="张三", role="项目经理", cert_no="京 123", cert_expiry="2099-12-31")
        ],
    )
    assert r11_personnel.rule.evaluate(ctx) == []


def test_r11_missing_cert_no() -> None:
    ctx = _ctx(
        score_items=[ScoreItemView(id=1, factor="项目经理", standard="具备建造师证书")],
        sections=[SectionView(id=1, title="项目管理机构与人员", body="x" * 60)],
        personnel=[PersonView(name="张三", role="项目经理", cert_no="", cert_expiry="2099-12-31")],
    )
    assert r11_personnel.rule.evaluate(ctx)[0].state is State.MUST_FIX


def test_r11_expired_cert() -> None:
    ctx = _ctx(
        score_items=[ScoreItemView(id=1, factor="项目经理", standard="具备建造师证书")],
        sections=[SectionView(id=1, title="项目管理机构与人员", body="x" * 60)],
        personnel=[
            PersonView(name="张三", role="项目经理", cert_no="京 123", cert_expiry="2000-01-01")
        ],
    )
    assert r11_personnel.rule.evaluate(ctx)[0].state is State.MUST_FIX


def test_r11_missing_key_role() -> None:
    ctx = _ctx(
        score_items=[
            ScoreItemView(id=1, factor="项目经理", standard="具备建造师证书"),
            ScoreItemView(id=2, factor="技术负责人", standard="具备高级职称"),
        ],
        sections=[SectionView(id=1, title="项目管理机构与人员", body="x" * 60)],
        personnel=[PersonView(name="张三", role="项目经理", cert_no="京 123", cert_expiry="2099-12-31")],
    )
    assert r11_personnel.rule.evaluate(ctx)[0].state is State.MUST_FIX


def test_r11_incidental_personnel_word_does_not_demand_chapter() -> None:
    """售后服务评分标准里带一句“机构设置完善、人员齐备”，不应逼货物项目补“项目管理机构与人员”章。"""
    ctx = _ctx(
        score_items=[
            ScoreItemView(
                id=1,
                factor="售后服务方案",
                standard="内容详尽完善，保障措施完整，机构设置完善、人员齐备，得 10 分",
            )
        ],
        sections=[SectionView(id=1, title="售后服务与培训", body="x" * 60)],
    )
    assert r11_personnel.rule.evaluate(ctx) == []


def test_r11_personnel_response_in_other_chapter_body() -> None:
    """标书把人员配置写在「其他评审因素应答」里时，不应误报缺“项目管理机构与人员”章。"""
    ctx = _ctx(
        score_items=[
            ScoreItemView(id=1, factor="履约保障", standard="项目负责人职称 1 分，质量检验人员 1 分"),
            ScoreItemView(id=2, factor="售后保障团队配置", standard="拟投入本项目售后团队人员，每提供 1 人得 0.5 分"),
        ],
        sections=[
            SectionView(id=1, title="售后服务方案", body="售后服务承诺。" * 10),
            SectionView(
                id=2,
                title="其他评审因素应答",
                body="我公司已组建由项目经理张建国牵头，技术负责人李文博、质量负责人赵敏构成的项目实施团队。",
            ),
        ],
        personnel=[
            PersonView(name="张建国", role="项目经理", cert_no="京 123", cert_expiry="2099-12-31"),
            PersonView(name="李文博", role="技术负责人", cert_no="京 456", cert_expiry="2099-12-31"),
            PersonView(name="赵敏", role="质量负责人", cert_no="京 789", cert_expiry="2099-12-31"),
        ],
    )
    assert r11_personnel.rule.evaluate(ctx) == []


def test_r12_prefers_deviation_table_over_generic_tech_chapter() -> None:
    ctx = _ctx(
        sections=[
            SectionView(id=1, title="施工组织设计与技术方案", body="x" * 60),
            SectionView(id=2, title="采购需求偏离表", body="（按招标文件格式填写）"),
        ],
    )
    result = r12_technical_deviation.rule.evaluate(ctx)[0]
    assert result.state is State.UNVERIFIABLE
    assert result.section_id == 2


def test_r12_technical_response_table_without_rows_is_unverifiable() -> None:
    ctx = _ctx(sections=[SectionView(id=1, title="技术标响应表", body="（按招标文件格式填写）")])
    result = r12_technical_deviation.rule.evaluate(ctx)[0]
    assert result.state is State.UNVERIFIABLE
    assert result.section_id == 1
    assert "对照表为空" in result.reason


def test_r12_generic_tech_chapter_without_params_is_not_applicable() -> None:
    """施工招标只有施工组织设计/技术方案，没有参数对照表时，不能报“对照表为空”。"""
    ctx = _ctx(sections=[SectionView(id=1, title="施工组织设计与技术方案", body="x" * 60)])
    assert r12_technical_deviation.rule.evaluate(ctx) == []


def test_r12_negative_deviation() -> None:
    ctx = _ctx(
        sections=[SectionView(id=1, title="技术参数响应", body="x" * 60)],
        tech_params=[TechParamView(item="管径", required="DN300", offered="DN250", deviation="negative")],
    )
    assert r12_technical_deviation.rule.evaluate(ctx)[0].state is State.MUST_FIX


def test_r12_unknown_deviation() -> None:
    ctx = _ctx(
        sections=[SectionView(id=1, title="技术参数响应", body="x" * 60)],
        tech_params=[TechParamView(item="管径", required="DN300", offered="DN300", deviation="待核")],
    )
    assert r12_technical_deviation.rule.evaluate(ctx)[0].state is State.UNVERIFIABLE


def test_r12_all_ok() -> None:
    ctx = _ctx(
        sections=[SectionView(id=1, title="技术参数响应", body="x" * 60)],
        tech_params=[
            TechParamView(item="管径", required="DN300", offered="DN300", deviation="none"),
            TechParamView(item="压力", required="1.0MPa", offered="1.6MPa", deviation="positive"),
        ],
    )
    assert r12_technical_deviation.rule.evaluate(ctx) == []


def test_r12_construction_qualitative_standard_without_table_chapter_passes() -> None:
    ctx = _ctx(
        sections=[SectionView(id=7, title="施工组织设计", body="x" * 60)],
        tech_params=[
            TechParamView(
                item="水利水电工程施工服务—执行标准",
                required="引用《水利水电工程标准施工招标文件》（2009年版）并根据最新规范补充",
                offered="满足",
                deviation="none",
            )
        ],
    )
    assert r12_technical_deviation.rule.evaluate(ctx) == []


def test_r12_missing_chapter_without_rows_still_unknown() -> None:
    ctx = _ctx(sections=[SectionView(id=7, title="施工组织设计", body="x" * 60)], tech_params=[])
    assert r12_technical_deviation.rule.evaluate(ctx)[0].state is State.UNVERIFIABLE


def test_build_context_maps_materials_and_tech() -> None:
    ctx = build_context(
        {"facts": [], "formats": [], "scores": [], "rejects": []},
        {"sections": []},
        {"sections": []},
        materials={
            "performances": [
                {"name": "甲项目", "amount": "100 万", "completed_at": "2025-01-01", "proof": "合同"}
            ],
            "personnel": [
                {"name": "张三", "role": "项目经理", "cert_no": "京 123", "cert_expiry": "2099-01-01"}
            ],
        },
        tech_params=[{"item": "管径", "required": "DN300", "offered": "DN300", "deviation": "none"}],
    )
    assert ctx.performances[0].name == "甲项目"
    assert ctx.personnel[0].cert_no == "京 123"
    assert ctx.tech_params[0].deviation == "none"

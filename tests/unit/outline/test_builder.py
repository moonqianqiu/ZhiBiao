from __future__ import annotations

from app.config import get_settings
from app.outline.builder import ScoreItemBrief, build_outline, classify
from app.outline.forms import FormItem


def forms(n: int = 15) -> list[FormItem]:
    base = [FormItem(title=f"{i}-1 表单{i}（格式）", page=180 + i) for i in range(1, n + 1)]
    return [FormItem(title="实质性格式要求", page=179), *base]


def scores(n: int = 30) -> list[ScoreItemBrief]:
    factors = [
        "施工组织设计",
        "质量保证措施",
        "安全文明施工方案",
        "工期与进度计划",
        "项目经理资格",
        "主要设备配置",
        "类似业绩",
        "售后服务方案",
        "投标报价",
        "企业信用",
        "投标文件完整性",
        "报价唯一性",
    ]
    return [
        ScoreItemBrief(id=i + 1, factor=factors[i % len(factors)], standard="", page=53)
        for i in range(n)
    ]


def test_every_score_item_is_mapped() -> None:
    result = build_outline(forms(), scores(30))
    assert len(result.mapping) == 30
    assert result.mapping_rate() == 1.0


def test_section_count_within_range() -> None:
    cfg = get_settings()
    result = build_outline(forms(), scores(30))
    assert cfg.outline_min_sections <= len(result.sections) <= cfg.outline_max_sections


def test_deterministic_across_runs() -> None:
    a = build_outline(forms(), scores(24))
    b = build_outline(forms(), scores(24))
    assert a.model_dump() == b.model_dump()


def test_forms_come_first_as_template() -> None:
    result = build_outline(forms(5), scores(5))
    head = result.sections[:5]
    assert all(s.source and s.source.startswith("format") for s in head)
    assert all(s.strategy == "template" for s in head)
    assert all(s.seq == i + 1 for i, s in enumerate(head))


def test_price_section_always_present() -> None:
    result = build_outline([], scores(0))
    assert any(s.title.startswith("投标报价说明") for s in result.sections)


def test_unknown_factor_goes_to_fallback_not_lost() -> None:
    result = build_outline([], [ScoreItemBrief(id=99, factor="神秘的评审因素")])
    assert result.mapping[99] > 0
    titles = [s.title for s in result.sections]
    assert "其他评审因素应答" in titles


def test_classify_prefers_specific_keyword() -> None:
    assert classify("施工组织设计", "") == "施工组织设计与技术方案"
    assert classify("投标报价", "") == "投标报价与清单"
    assert classify("神秘因素", "") is None


def test_procedural_rows_are_ignored_not_chaptered() -> None:
    items = [
        ScoreItemBrief(id=1, factor="投标人得分", standard="投标人得分=A+B+C+D"),
        ScoreItemBrief(id=2, factor="评分分值计算", standard="保留小数点后两位"),
        ScoreItemBrief(id=3, factor="施工组织设计", standard=""),
    ]
    result = build_outline([], items)
    assert result.stats["ignored"] == 2
    assert result.stats["eligible"] == 1
    assert set(result.mapping) == {3}
    assert result.mapping_rate() == 1.0
    assert all("投标人得分" not in s.title for s in result.sections)


def test_veto_and_rule_kinds_are_ignored_not_chaptered() -> None:
    """抽取分类为 veto/rule 的行（即使因素名看起来像评分项）也不生成应答章节。"""
    items = [
        ScoreItemBrief(id=1, kind="veto", factor="公平竞争", standard="不得串通投标"),
        ScoreItemBrief(id=2, kind="rule", factor="评标办法", standard="综合评估法"),
        ScoreItemBrief(id=3, kind="score", factor="施工组织设计", standard="", max_score=20),
    ]
    result = build_outline([], items)
    assert result.stats["ignored"] == 2
    assert result.stats["eligible"] == 1
    assert set(result.mapping) == {3}


def test_price_sheet_form_replaces_builtin_price_chapter() -> None:
    """格式章已给「开标一览表」时复用它，不再另起内置报价章（否则标书里两张开标一览表）。"""
    fs = [
        FormItem(title="封面", page=60),
        FormItem(title="开标一览表", page=63),
        FormItem(title="投标函", page=61),
    ]
    items = [
        ScoreItemBrief(id=1, factor="投标报价", standard="", page=45),
        ScoreItemBrief(id=2, factor="施工组织设计", standard="", page=46),
    ]
    result = build_outline(fs, items)
    titles = [s.title for s in result.sections]
    assert "开标一览表" in titles
    assert not any(t.startswith("投标报价说明") for t in titles)
    sheet = next(s for s in result.sections if s.title == "开标一览表")
    assert result.mapping[1] == sheet.seq
    assert 1 in sheet.score_item_ids
    assert result.mapping[2] > 0


def test_price_sheet_form_with_lot_label_replaces_builtin_price_chapter() -> None:
    """多标段常见标题「格式一：开标（唱标）一览表」同样要认作报价一览表，不再另起内置报价章。"""
    fs = [FormItem(title="格式一：开标（唱标）一览表", page=68), FormItem(title="投标总报价组成一览表", page=69)]
    items = [ScoreItemBrief(id=1, factor="投标报价", standard="", page=45)]
    result = build_outline(fs, items)
    titles = [s.title for s in result.sections]
    assert not any(t.startswith("投标报价说明") for t in titles)
    sheet = next(s for s in result.sections if "开标（唱标）一览表" in s.title)
    assert result.mapping[1] == sheet.seq


def test_narrative_format_chapters_are_written_and_absorb_same_name_scores() -> None:
    """格式章里的自拟章节不能变成空模板，同名评分项应挂到该章而不是另起重复章节。"""
    fs = [
        FormItem(title="开标一览表", page=64),
        FormItem(title="项目实施方案", page=70, requirement="需根据采购内容及评审因素提供，无固定格式"),
        FormItem(title="质保措施及承诺", page=70, requirement="需根据采购内容及评审因素提供，无固定格式"),
        FormItem(title="售后服务方案", page=70, requirement="需根据采购内容及评审因素提供，无固定格式"),
    ]
    items = [
        ScoreItemBrief(id=1, factor="项目实施方案", standard="方案完整可行，最高10分", max_score=10),
        ScoreItemBrief(id=2, factor="质保措施及承诺", standard="内容全面，最高10分", max_score=10),
        ScoreItemBrief(id=3, factor="售后服务方案", standard="响应及时，最高10分", max_score=10),
        ScoreItemBrief(id=4, factor="类似业绩", standard="每提供1个得2分", max_score=5),
    ]
    result = build_outline(fs, items)
    by_title = {s.title: s for s in result.sections}
    for title, score_id in (("项目实施方案", 1), ("质保措施及承诺", 2), ("售后服务方案", 3)):
        sec = by_title[title]
        assert sec.strategy == "llm"
        assert sec.target_words > 0
        assert result.mapping[score_id] == sec.seq
        assert score_id in sec.score_item_ids
    # 不再额外生成与格式章重复的空模板/泛化分类章
    assert sum(1 for s in result.sections if s.title == "项目实施方案") == 1
    assert not any(s.title == "投标文件编制与形式响应" for s in result.sections)
    assert result.mapping[4] > 0


def test_narrative_format_host_absorbs_overlapping_score_category() -> None:
    """格式章自拟「施工组织设计」与分类「施工组织设计与技术方案」重合时不能写两遍。"""
    fs = [FormItem(title="施工组织设计", page=190, requirement="文字结合图表，含质量、安全、进度、环保等方案")]
    items = [
        ScoreItemBrief(id=1, factor="施工组织设计", standard="按评审因素计分", max_score=10),
        ScoreItemBrief(id=2, factor="施工方案与技术措施", standard="针对性强", max_score=4),
    ]
    result = build_outline(fs, items)
    assert [s.title for s in result.sections].count("施工组织设计") == 1
    assert not any(s.title == "施工组织设计与技术方案" for s in result.sections)
    host = next(s for s in result.sections if s.title == "施工组织设计")
    assert host.strategy == "llm"
    assert set(host.score_item_ids) == {1, 2}
    assert result.mapping[1] == host.seq and result.mapping[2] == host.seq


def test_narrative_format_chapter_not_swallowed_by_merge_cap() -> None:
    cfg = get_settings()
    fs = [FormItem(title=f"格式{i}：表单{i}声明函", page=100 + i) for i in range(1, cfg.outline_max_sections + 5)]
    fs.append(FormItem(title="应急预案", page=90, requirement="无固定格式"))
    result = build_outline(fs, [ScoreItemBrief(id=1, factor="应急预案", standard="", max_score=5)])
    sec = next(s for s in result.sections if s.title == "应急预案")
    assert sec.strategy == "llm"
    assert result.mapping[1] == sec.seq


def test_required_forms_are_not_merged_away_under_cap() -> None:
    """真实政府采购格式章常有 20+ 份表单：上限内每个必备表单都要独立成章，不能被并进“其他格式与附件”。"""
    many = [FormItem(title=f"格式{i}：表单{i}声明函", page=100 + i) for i in range(1, 22)]
    result = build_outline(many, scores(30))
    titles = [s.title for s in result.sections]
    for i in range(1, 22):
        assert f"格式{i}：表单{i}声明函" in titles
    assert all(s.source != "builtin:merge" for s in result.sections)

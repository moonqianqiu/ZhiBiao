"""评分点响应矩阵的纯函数测试（不依赖数据库）。"""

from __future__ import annotations

from app.services.matrix import compute_matrix


def _sections() -> list[dict]:
    return [
        {
            "id": 11,
            "seq": 1,
            "title": "施工组织设计",
            "body": "施工组织设计、施工进度计划、质量保证措施、安全生产与文明施工措施。",
            "word_count": 30,
        },
        {
            "id": 12,
            "seq": 2,
            "title": "技术参数响应",
            "body": "技术参数逐项响应，技术偏离表无负偏离。",
            "word_count": 22,
        },
        {
            "id": 13,
            "seq": 3,
            "title": "售后",
            "body": "售后服务承诺：响应时间、质保期、培训计划。",
            "word_count": 20,
        },
    ]


def _scores() -> list[dict]:
    return [
        {"seq": 1, "factor": "施工组织设计", "standard": "内容完整", "max_score": 15, "page": 40},
        {"seq": 2, "factor": "类似项目业绩", "standard": "提供合同扫描件", "max_score": 10, "page": 41},
        {"seq": 3, "factor": "评标办法说明", "standard": "按评标程序执行", "max_score": None, "page": 42},
        {"seq": 4, "factor": "技术参数响应", "standard": "无负偏离", "max_score": 20, "page": 43},
        {"seq": 5, "factor": "售后服务方案", "standard": "响应及时", "max_score": 5, "page": 44},
        {"seq": 6, "factor": "项目人员配置", "standard": "人员齐全", "max_score": None, "page": 45},
    ]


def test_matrix_maps_scores_and_statuses() -> None:
    m = compute_matrix(
        _scores(),
        _sections(),
        {1: [11], 4: [12], 5: [13]},
        [
            {"rule_id": "R03", "state": "must_fix", "message": "评分项「类似项目业绩」没有对应章节", "page": 41},
            {"rule_id": "R12", "state": "must_fix", "message": "技术参数有负偏离", "page": 43},
        ],
    )
    by_seq = {i["seq"]: i for i in m["items"]}
    assert by_seq[1]["status"] == "responded"
    assert by_seq[1]["primary_section_seq"] == 1
    assert by_seq[1]["coverage"] >= 0.34

    # 有分值但没映射（R03 必须修）
    assert by_seq[2]["status"] == "must_fix"
    assert "R03" in by_seq[2]["reason"]

    # 程序说明：不需应答
    assert by_seq[3]["status"] == "not_required"

    # 已映射但 R12 有负偏离：关联规则把状态提升为必须修
    assert by_seq[4]["status"] == "must_fix"
    assert by_seq[4]["primary_section_id"] == 12
    assert any(r["rule_id"] == "R12" for r in by_seq[4]["related_rules"])

    # 没抽到分值且没映射：无法核验
    assert by_seq[6]["status"] == "unverifiable"

    stats = m["stats"]
    assert stats["total"] == 6
    assert stats["not_required"] == 1
    assert stats["required"] == 5
    assert stats["must_fix"] == 2
    assert stats["responded"] == 2
    assert stats["score_total"] == 50
    assert stats["missing_score"] == 1
    assert stats["hundred_scale_ok"] is False


def test_matrix_flags_low_keyword_coverage() -> None:
    scores = [{"seq": 1, "factor": "智慧校园运维平台", "standard": "功能完整", "max_score": 10, "page": 1}]
    sections = [
        {
            "id": 5,
            "seq": 1,
            "title": "项目理解",
            "body": "本章介绍项目背景与整体目标，内容宽泛，没有提到具体系统名称。",
            "word_count": 30,
        }
    ]
    m = compute_matrix(scores, sections, {1: [5]}, [])
    item = m["items"][0]
    assert item["status"] == "partial"
    assert item["coverage"] < 0.34
    assert "关键词覆盖率" in item["reason"]


def test_matrix_empty_mapped_section_is_must_fix() -> None:
    scores = [{"seq": 1, "factor": "施工组织设计", "standard": "内容完整", "max_score": 15, "page": 1}]
    sections = [{"id": 9, "seq": 1, "title": "施工组织设计", "body": "", "word_count": 0}]
    m = compute_matrix(scores, sections, {1: [9]}, [])
    assert m["items"][0]["status"] == "must_fix"
    assert "正文为空" in m["items"][0]["reason"]
from app.config import Settings
from app.extraction import extract_all
from app.parsing.dto import ParsedPage, ParsedSection, ParsedTender

CFG = Settings()


def _parsed() -> ParsedTender:
    return ParsedTender(
        source="fake",
        page_count=3,
        pages=[
            ParsedPage(page_no=1, text="招标公告\n项目名称：某某供水工程\n项目编号：ZB-001"),
            ParsedPage(page_no=2, text="投标人须知前附表\n最高投标限价：333.37万元\n工期：120 日历天"),
            ParsedPage(page_no=3, text="评标办法前附表\n施工组织设计 20 分"),
        ],
        sections=[
            ParsedSection(seq=1, title="招标公告", start_page=1, end_page=2),
            ParsedSection(seq=2, title="评标办法", start_page=3, end_page=3),
        ],
    )


class FakeLLM:
    available = True

    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.calls = 0

    def call_json(self, system: str, user: str, **_kwargs) -> dict:
        self.calls += 1
        return self.payload


def test_bad_quote_becomes_unverifiable_and_best_fact_wins():
    payload = {
        "facts": [
            {"fact_key": "project_name", "value": "某某供水工程", "page": 1, "source_quote": "项目名称：某某供水工程"},
            {"fact_key": "project_name", "value": "错误名称", "page": 1, "source_quote": "项目名称：另一个工程"},
            {"fact_key": "price_cap", "value": "333.37", "unit": "万元", "page": 2, "source_quote": "最高投标限价：333.37万元"},
        ]
    }
    r = extract_all(_parsed(), FakeLLM(payload), CFG, modules=("basic",))
    by_key = {f.fact_key: f for f in r.facts}
    assert by_key["project_name"].state == "ok"
    assert by_key["project_name"].value == "某某供水工程"
    assert by_key["price_cap"].unit == "万元"


def test_scores_without_verifiable_quote_are_dropped():
    payload = {
        "scores": [
            {"factor": "施工组织设计", "standard": "20 分", "max_score": 20, "page": 3, "source_quote": "施工组织设计 20 分"},
            {"factor": "编造项", "standard": "", "max_score": 5, "page": 3, "source_quote": "并不存在的原文"},
        ]
    }
    r = extract_all(_parsed(), FakeLLM(payload), CFG, modules=("scoring",))
    assert [s.factor for s in r.scores] == ["施工组织设计"]
    assert r.scores[0].seq == 1
    # 老 prompt 没给 kind：默认按评分项处理（R03 还会用“有没有分值”兜底）
    assert r.scores[0].kind == "score"


def test_score_kind_is_parsed_and_invalid_falls_back_to_score():
    payload = {
        "scores": [
            {"kind": "score", "factor": "施工组织设计", "standard": "20 分", "max_score": 20, "page": 3,
             "source_quote": "施工组织设计 20 分"},
            {"kind": "veto", "factor": "形式评审", "standard": "通过/不通过", "max_score": None, "page": 3,
             "source_quote": "评标办法前附表"},
            {"kind": "rule", "factor": "评标程序", "standard": "", "max_score": None, "page": 3,
             "source_quote": "评标办法前附表"},
            {"kind": "unknown-kind", "factor": "怪东西", "standard": "", "max_score": None, "page": 3,
             "source_quote": "评标办法前附表"},
        ]
    }
    r = extract_all(_parsed(), FakeLLM(payload), CFG, modules=("scoring",))
    by_factor = {s.factor: s.kind for s in r.scores}
    assert by_factor == {"施工组织设计": "score", "形式评审": "veto", "评标程序": "rule", "怪东西": "score"}


def test_deadline_repair_prefers_dated_clause_over_rebid_sentence():
    parsed = ParsedTender(
        source="fake",
        page_count=2,
        pages=[
            ParsedPage(page_no=1, text="8.1 重新招标\n（1）投标截止时间止，投标人少于3 个的，招标人将重新招标。"),
            ParsedPage(page_no=2, text="4.2.1 投标截止时间 2023-11-14 13:30:00\n4.2.3 投标文件是否退还"),
        ],
        sections=[ParsedSection(seq=1, title="投标人须知", start_page=1, end_page=2)],
    )
    payload = {
        "facts": [
            {
                "fact_key": "deadline",
                "value": "投标截止时间止，投标人少于3个的，招标人将重新招标",
                "page": 1,
                "source_quote": "投标截止时间止，投标人少于3 个的，招标人将重新招标",
            }
        ]
    }
    r = extract_all(parsed, FakeLLM(payload), CFG, modules=("basic",))
    d = next(f for f in r.facts if f.fact_key == "deadline")
    assert d.page == 2
    assert d.value == "2023-11-14 13:30:00"
    assert d.state == "ok"
    assert "2023-11-14" in (d.source_quote or "")


def test_deadline_sentence_is_dropped_when_no_dated_deadline_exists():
    parsed = ParsedTender(
        source="fake",
        page_count=1,
        pages=[ParsedPage(page_no=1, text="（1）投标截止时间止，投标人少于3个的，招标人将重新招标。")],
        sections=[ParsedSection(seq=1, title="投标人须知", start_page=1, end_page=1)],
    )
    payload = {
        "facts": [
            {
                "fact_key": "deadline",
                "value": "投标截止时间止，投标人少于3个的，招标人将重新招标",
                "page": 1,
                "source_quote": "投标截止时间止，投标人少于3个的，招标人将重新招标",
            }
        ]
    }
    r = extract_all(parsed, FakeLLM(payload), CFG, modules=("basic",))
    assert all(f.fact_key != "deadline" for f in r.facts)


def test_rejects_are_deduped():
    payload = {
        "rejects": [
            {"clause": "未按要求签字盖章", "stage": "evaluation", "page": 2, "source_quote": "工期：120 日历天"},
            {"clause": "未按要求 签字盖章", "stage": "evaluation", "page": 2, "source_quote": "工期：120 日历天"},
        ]
    }
    r = extract_all(_parsed(), FakeLLM(payload), CFG, modules=("reject",))
    assert len(r.rejects) == 1

def test_project_code_scan_accepts_system_generated_statement_and_skips_blank_form() -> None:
    parsed = ParsedTender(
        source="fake",
        page_count=3,
        pages=[
            ParsedPage(page_no=1, text="招标公告\n密云区太师屯镇龙潭沟供水工程\n（招标项目编号：以北京市公共资源综合交易系统生成编号为准），现进行公开招标"),
            ParsedPage(page_no=2, text="投标文件格式\n项目编号：\n年 月 日"),
            ParsedPage(page_no=3, text="格式\n项目编号： 年 月 日"),
        ],
        sections=[ParsedSection(seq=1, title="招标公告", start_page=1, end_page=3)],
    )
    r = extract_all(parsed, FakeLLM({"facts": []}), CFG, modules=("basic",))
    got = next(f for f in r.facts if f.fact_key == "project_code")
    assert got.value == "以北京市公共资源综合交易系统生成编号为准"
    assert got.page == 1
    assert got.state == "ok"


def test_price_cap_unit_follows_budget_when_same_number_in_yuan() -> None:
    from app.extraction.dto import FactItem, FactSet
    from app.extraction.runner import _merge

    result = FactSet(
        facts=[
            FactItem(fact_key="budget", value="333.370929", unit="万元", page=9, state="ok"),
            FactItem(fact_key="price_cap", value="333.370929", unit="元", page=9, state="ok"),
        ]
    )
    _merge(result)
    cap = next(f for f in result.facts if f.fact_key == "price_cap")
    assert cap.unit == "万元"

    other = FactSet(
        facts=[
            FactItem(fact_key="budget", value="333.370929", unit="万元", page=9, state="ok"),
            FactItem(fact_key="price_cap", value="300.00", unit="元", page=9, state="ok"),
        ]
    )
    _merge(other)
    assert next(f for f in other.facts if f.fact_key == "price_cap").unit == "元"


def test_project_code_rejects_next_line_purchase_method_and_prefers_plan_code() -> None:
    parsed = ParsedTender(
        source="fake",
        page_count=2,
        pages=[
            ParsedPage(
                page_no=1,
                text="3.项目编号：\n4.采购方式：公开招标\n采购计划编号：2026NCZ(WZ)002976",
            ),
            ParsedPage(page_no=2, text="投标文件格式\n项目编号："),
        ],
        sections=[ParsedSection(seq=1, title="招标公告", start_page=1, end_page=2)],
    )
    llm = FakeLLM(
        {
            "facts": [
                {
                    "fact_key": "project_code",
                    "value": "4.采购方式：公开招标",
                    "page": 1,
                    "source_quote": "3.项目编号：\n4.采购方式：公开招标",
                    "state": "ok",
                }
            ]
        }
    )
    r = extract_all(parsed, llm, CFG, modules=("basic",))
    got = next(f for f in r.facts if f.fact_key == "project_code")
    assert got.value == "2026NCZ(WZ)002976"

from __future__ import annotations

from app.generation.branches import (
    build_placeholder_body,
    build_quoted_fallback,
    build_template_body,
)
from app.outline.dto import OutlineSection
from app.rules.context import FactView


def facts() -> dict[str, FactView]:
    return {
        "project_name": FactView(key="project_name", value="某供水工程", state="ok", page=1),
        "price_cap": FactView(key="price_cap", value="300", unit="万元", state="ok", page=3),
    }


def test_template_fills_known_and_flags_missing() -> None:
    body, warnings = build_template_body("开标一览表", facts())
    assert "某供水工程" in body
    assert "300 万元" in body
    assert "【待填写：项目编号】" in body
    assert warnings


def test_qualification_template_requires_scan_not_project_fields() -> None:
    from app.generation.branches import build_template_blocks

    blocks, warnings = build_template_blocks("营业执照等证明文件", facts())
    text = "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text")
    assert "【此处插入：营业执照等证明文件原件扫描件】" in text
    assert "项目编号" not in text
    assert warnings


from app.generation.blocks import split_paragraphs


def test_split_paragraphs_keeps_heading_lines_separate() -> None:
    blocks = split_paragraphs("一、团队组织架构\n本项目实行项目经理负责制。\n二、岗位职责\n各岗位分工明确。")
    assert [b["text"] for b in blocks] == [
        "一、团队组织架构",
        "本项目实行项目经理负责制。",
        "二、岗位职责",
        "各岗位分工明确。",
    ]


def test_quote_template_has_total_price_and_notes() -> None:
    body, _ = build_template_body("投标报价说明及开标一览表", facts())
    assert "投标总报价（小写）" in body
    assert "投标总报价（大写）" in body
    assert "报价说明" in body


def test_quote_detail_template_is_not_summary_table() -> None:
    body, _ = build_template_body("投标分项报价表", facts())
    assert "投标总报价（小写）" in body
    assert "合计" not in body or "金额" in body
    assert "仓储与配送费" not in body
    assert "售后服务费" not in body
    assert "物资采购费" not in body
    assert "报价说明" not in body


def test_quoted_without_source_is_degraded_note() -> None:
    blocks, warnings = build_quoted_fallback("投标函", page=183)
    text = "\n".join(b.get("text", "") for b in blocks)
    assert "【待照录：投标函" in text
    assert warnings


def test_tidy_quoted_blocks_repairs_split_placeholder_and_duplicate_item() -> None:
    from app.generation.blocks import tidy_quoted_blocks

    blocks = [
        {"type": "text", "text": "1.（标的名称），属于（采购文件中明确的所属行业）行业；制造商为（企业"},
        {"type": "text", "text": "1，"},
        {"type": "text", "text": "名称），从业人员______人，营业收入为______万元，资产总额为______万元"},
        {"type": "text", "text": "属于（中型企业、小型企业、微型企业）；"},
        {"type": "text", "text": "2.（标的名称），属于（采购文件中明确的所属行业）行业；制造商为（企业"},
        {"type": "text", "text": "名称），从业人员______人，营业收入为______万元，资产总额为______万元，属"},
        {"type": "text", "text": "于（中型企业、小型企业、微型企业）；"},
        {"type": "text", "text": "……"},
    ]
    got = [b["text"] for b in tidy_quoted_blocks(blocks)]
    assert "1，" not in got
    assert any("制造商为（企业名称），从业人员" in t for t in got)
    assert any("资产总额为______万元，属于（中型企业" in t for t in got)
    assert any(t.endswith("于（中型企业、小型企业、微型企业）；") for t in got)

    filled = [
        {"type": "text", "text": "1.职工会员普惠服务，属于商务服务业行业；制造商为某公司，从业人员86人，营业收入为2800万元，资产总额为1950万元，属于小型企业；"},
        {"type": "text", "text": "2.职工会员普惠服务，属于商务服务业行业；制造商为某公司，从业人员86人，营业收入为2800万元，资产总额为1950万元，属于小型企业；"},
        {"type": "text", "text": "……"},
    ]
    deduped = tidy_quoted_blocks(filled)
    assert len(deduped) == 1
    assert deduped[0]["text"].startswith("1.")


def test_quoted_blocks_does_not_swallow_next_form_when_page_is_short() -> None:
    from app.generation.blocks import quoted_blocks

    pages = {
        58: {
            "page_no": 58,
            "blocks": [
                {"type": "text", "text": "格式二：法定代表人身份证明书"},
                {"type": "text", "text": "单位名称：________"},
            ],
        },
        59: {
            "page_no": 59,
            "blocks": [
                {"type": "text", "text": "格式三：授权委托书"},
                {"type": "text", "text": "本授权委托书声明：我(姓名)系(投标人名称)的法定代表人。"},
            ],
        },
    }
    blocks = quoted_blocks("格式二：法定代表人身份证明书", 58, pages, {}, stop_pages={58, 59})
    texts = [b["text"] for b in blocks if b["type"] == "text"]
    assert texts == ["单位名称：________"], "短页不能把下一页的新格式整段吞进来"
    # 即使没传 stop_pages，下一页开头是「格式三：」也应视为新格式页而停止续页
    blocks2 = quoted_blocks("格式二：法定代表人身份证明书", 58, pages, {})
    assert [b["text"] for b in blocks2 if b["type"] == "text"] == ["单位名称：________"]


def test_quoted_blocks_does_not_swallow_parenthetical_next_section() -> None:
    from app.generation.blocks import quoted_blocks

    pages = {
        112: {"page_no": 112, "blocks": [{"type": "text", "text": "如果我方为本项目中标人，按约定缴纳代理服务费。"}, {"type": "text", "text": "年月日"}]},
        113: {"page_no": 113, "blocks": [{"type": "text", "text": "（六）其他需要提供的资料"}, {"type": "text", "text": "投标人自行填报。"}]},
    }
    blocks = quoted_blocks("（五）及时缴纳代理费承诺函", 112, pages, {}, stop_pages={112})
    assert [b["text"] for b in blocks if b["type"] == "text"] == [
        "如果我方为本项目中标人，按约定缴纳代理服务费。",
        "年月日",
    ]


def test_quoted_blocks_still_continues_same_form_to_next_page() -> None:
    from app.generation.blocks import quoted_blocks

    pages = {
        1: {"page_no": 1, "blocks": [{"type": "text", "text": "格式一：投标函"}, {"type": "text", "text": "致：招标人"}]},
        2: {"page_no": 2, "blocks": [{"type": "text", "text": "投标人：（盖章）"}, {"type": "text", "text": "日期：____年__月__日"}]},
    }
    blocks = quoted_blocks("格式一：投标函", 1, pages, {}, stop_pages={1})
    assert [b["text"] for b in blocks if b["type"] == "text"] == [
        "致：招标人",
        "投标人：（盖章）",
        "日期：____年__月__日",
    ]


def test_placeholder_mentions_scan() -> None:
    body = build_placeholder_body("营业执照", page=47)
    assert "扫描件" in body
    assert "第 47 页" in body


class FakeLLM:
    def __init__(self, text: str) -> None:
        self.text = text
        self.calls = 0

    def call_text(self, system: str, user: str, max_tokens: int | None = None) -> str:
        self.calls += 1
        return self.text


def test_llm_branch_runs_and_postprocesses() -> None:
    from app.generation.writer import write_section

    sec = OutlineSection(id=2, seq=2, title="施工组织设计", strategy="llm", target_words=100)
    draft = write_section(
        sec, facts(), llm=FakeLLM("第三章 施工组织设计\n我方按要求组织施工，配置 12 名人员。"), factors=["施工组织"]
    )
    assert draft.strategy == "llm"
    assert "第三章" not in draft.body
    assert "12 名人员" in draft.body


def test_llm_unavailable_degrades_to_outline_draft() -> None:
    from app.generation.writer import write_section
    from app.llm.client import LLMUnavailable

    class DownLLM:
        def call_text(self, *a, **k):
            raise LLMUnavailable("模拟断网")

    sec = OutlineSection(id=3, seq=3, title="质量保证措施", strategy="llm", target_words=100)
    draft = write_section(sec, facts(), llm=DownLLM(), factors=["质量"])
    assert draft.status == "degraded"
    assert any("模型不可用" in w for w in draft.warnings)

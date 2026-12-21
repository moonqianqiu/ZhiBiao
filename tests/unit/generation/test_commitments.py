from __future__ import annotations

from app.agent import write as agent_write
from app.config import get_settings
from app.generation.commitments import (
    FALLBACK_WARNING,
    KEYWORDS,
    commitment_checklist,
    ensure_commitment_clauses,
    extract_fact_values,
    is_commitment_carrier,
)
from app.generation.writer import write_all
from app.outline.dto import OutlineSection
from app.rules.context import FactView


def _facts() -> dict[str, FactView]:
    return {
        "project_name": FactView(key="project_name", value="测试项目", state="ok", page=1),
        "bid_validity": FactView(key="bid_validity", value="90", unit="日", state="ok", page=2),
        "duration": FactView(key="duration", value="合同签订后 30 日历天", state="ok", page=2),
        "quality_standard": FactView(key="quality_standard", value="一次性验收合格", state="ok", page=3),
    }


class PromptFakeLLM:
    def __init__(self, body: str = "") -> None:
        self.prompts: list[str] = []
        self.body = body or (
            "本项目将按招标文件要求组织实施，建立完善的组织保障与质量进度控制机制，"
            "明确各阶段工作节点、责任分工与验收流程，确保按期保质完成全部工作内容。"
        )

    def call_text(self, system: str, user: str, max_tokens: int | None = None) -> str:
        self.prompts.append(user)
        return self.body


def test_checklist_and_carrier_detection() -> None:
    checklist = commitment_checklist(_facts())
    for key in KEYWORDS:
        assert key in checklist
    assert "90 日" in checklist
    assert "一次性验收合格" in checklist
    assert is_commitment_carrier("投标文件编制与形式响应")
    assert is_commitment_carrier("其他评审因素应答")
    assert is_commitment_carrier("技术方案", ["售后服务方案 10 分", "工期承诺 5 分"])
    assert not is_commitment_carrier("技术参数偏离表")
    assert not is_commitment_carrier("项目实施组织")


def test_ensure_commitment_clauses_matches_r14_threshold() -> None:
    # 缺 3 项：按 R14 口径补写缺失关键词（含“承诺”）
    body = "我方承诺提供履约担保并确保质量目标达标，并按期交付。"
    merged, patched = ensure_commitment_clauses(body, _facts())
    assert patched
    assert merged.startswith(body)
    assert all(key in merged for key in KEYWORDS)
    assert "承诺" in merged
    assert "90 日" in merged
    # 仅缺 1 项：R14 已通过，不画蛇添足
    near = "我方承诺：投标有效期满足要求，履约担保、质量目标、售后服务均按招标文件执行。"
    same, patched2 = ensure_commitment_clauses(near, _facts())
    assert not patched2 and same == near
    # 五个关键词齐全但没有任何“承诺”表述：补一句承诺收束
    no_promise = "投标有效期、履约担保、质量目标、工期、售后服务均按招标文件执行。"
    merged3, patched3 = ensure_commitment_clauses(no_promise, _facts())
    assert patched3 and "郑重作出承诺" in merged3


def test_writer_injects_checklist_only_for_carrier_and_falls_back() -> None:
    sections = [
        OutlineSection(id=1, seq=1, title="技术方案", strategy="llm", target_words=120),
        OutlineSection(id=2, seq=2, title="其他评审因素应答", strategy="llm", target_words=120),
    ]
    llm = PromptFakeLLM()
    result = write_all(
        sections,
        _facts(),
        llm=llm,  # type: ignore[arg-type]
        max_workers=1,
        factors_by_section={1: ["技术方案"], 2: ["商务响应"]},
    )
    assert "必须写明的承诺事项" not in llm.prompts[0]
    assert "必须写明的承诺事项" in llm.prompts[1]
    plain, carrier = result.sections
    assert all(key not in plain.body for key in KEYWORDS)
    assert all(key in carrier.body for key in KEYWORDS)
    assert FALLBACK_WARNING in carrier.warnings


def test_writer_falls_back_to_first_llm_section_when_no_carrier() -> None:
    sections = [
        OutlineSection(id=1, seq=1, title="实施方案", strategy="llm", target_words=120),
        OutlineSection(id=2, seq=2, title="项目管理机构", strategy="llm", target_words=120),
    ]
    llm = PromptFakeLLM()
    result = write_all(sections, _facts(), llm=llm, max_workers=1)  # type: ignore[arg-type]
    first, second = result.sections
    assert all(key in first.body for key in KEYWORDS)
    assert FALLBACK_WARNING in first.warnings
    assert all(key not in second.body for key in KEYWORDS)


def test_agent_writer_injects_checklist_and_falls_back() -> None:
    extract = {
        "facts": [
            {"fact_key": "bid_validity", "value": "90", "unit": "日", "state": "ok", "page": 2},
            {"fact_key": "duration", "value": "合同签订后 30 日历天", "state": "ok", "page": 2},
            {
                "fact_key": "quality_standard",
                "value": "一次性验收合格",
                "state": "ok",
                "page": 3,
            },
        ],
        "scores": [],
    }
    outline = {
        "sections": [
            {"seq": 1, "title": "其他评审因素应答", "strategy": "llm", "score_item_ids": []},
        ]
    }
    llm = PromptFakeLLM()
    draft = agent_write.write_section(
        outline["sections"][0],
        extract=extract,
        outline=outline,
        parse=None,
        llm=llm,  # type: ignore[arg-type]
        cfg=get_settings(),
        neighbor_rows=None,
        bidder_text="- 投标人：某公司",
        decision_text="",
    )
    assert "必须写明的承诺事项" in llm.prompts[0]
    assert all(key in draft.body for key in KEYWORDS)
    assert FALLBACK_WARNING in draft.warnings
    assert extract_fact_values(extract)["bid_validity"] == "90 日"
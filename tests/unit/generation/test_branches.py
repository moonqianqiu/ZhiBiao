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


def test_quoted_without_source_is_degraded_note() -> None:
    blocks, warnings = build_quoted_fallback("投标函", page=183)
    text = "\n".join(b.get("text", "") for b in blocks)
    assert "【待照录：投标函" in text
    assert warnings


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

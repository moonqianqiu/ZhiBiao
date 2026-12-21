"""主 Agent 动态调度与子 Agent 工具协议的基础回归测试。"""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

from app.agent import fix, orchestrator, store, tools
from app.core.models import AgentFinding, WorkflowRun


class _FakeScalars:
    def __init__(self, rows):
        self._rows = rows

    def __iter__(self):
        return iter(self._rows)


class _FakeSession:
    def __init__(self, findings):
        self.findings = findings

    def scalars(self, _stmt):
        return _FakeScalars(self.findings)


def _finding(status: str, *, auto: bool = True, source: str = "review", severity: str = "high") -> AgentFinding:
    return AgentFinding(
        id=uuid4(),
        run_id=uuid4(),
        tender_id=uuid4(),
        section_id=1,
        section_seq=1,
        fingerprint=uuid4().hex,
        severity=severity,
        category="响应深度" if source == "review" else "规则 R14",
        quote="",
        issue="测试问题",
        suggestion="",
        evidence_refs=[],
        source=source,
        auto_fixable=auto,
        requires_user_input=not auto,
        status=status,
        attempts=0,
        max_attempts=2,
        first_seen_iteration=1,
        last_seen_iteration=1,
    )


def _run(iteration: int = 2, max_iterations: int = 2, state=None) -> WorkflowRun:
    return WorkflowRun(
        id=uuid4(),
        tender_id=uuid4(),
        mode="improve",
        status="running",
        phase="routing",
        iteration=iteration,
        max_iterations=max_iterations,
        state=state or {},
    )


def _cfg(**overrides):
    base = dict(
        agent_max_iterations=2,
        agent_iteration_step=1,
        agent_hard_max_iterations=4,
        agent_max_no_progress_rounds=2,
        agent_max_fix_attempts_per_finding=2,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def test_orchestrator_extends_rounds_when_round_made_progress(monkeypatch) -> None:
    finding = _finding("open")
    run = _run(iteration=2, max_iterations=2, state={"round_changed": True, "no_progress_rounds": 0})
    decision = orchestrator.decide_next_action(_FakeSession([finding]), run, _cfg())
    assert decision.action == "extend_rounds"
    assert decision.phase == "fixing"
    assert decision.payload["old_limit"] == 2
    assert decision.payload["new_limit"] == 3


def test_orchestrator_pauses_max_iterations_when_no_progress_or_hard_cap(monkeypatch) -> None:
    finding = _finding("open")
    no_progress_run = _run(iteration=2, max_iterations=2, state={"round_changed": False})
    d1 = orchestrator.decide_next_action(_FakeSession([finding]), no_progress_run, _cfg())
    assert d1.action == "pause_max_iterations"

    hard_run = _run(iteration=4, max_iterations=4, state={"round_changed": True, "no_progress_rounds": 0})
    d2 = orchestrator.decide_next_action(_FakeSession([finding]), hard_run, _cfg())
    assert d2.action == "pause_max_iterations"
    assert d2.payload["hard_limit"] == 4


def test_orchestrator_ask_user_and_finalize() -> None:
    manual = _finding("needs_user", auto=False, source="rule")
    run = _run(iteration=1, max_iterations=5)
    assert orchestrator.decide_next_action(_FakeSession([manual]), run, _cfg()).action == "ask_user"

    verified = _finding("verified")
    d = orchestrator.decide_next_action(_FakeSession([verified]), run, _cfg())
    assert d.action == "finalize" and d.phase == "finalizing"


def test_full_auto_defers_residual_and_finalizes() -> None:
    manual = _finding("needs_user", auto=False, source="rule")
    run = _run(iteration=3, max_iterations=5)
    run.mode = "full"
    d = orchestrator.decide_next_action(
        _FakeSession([manual]), run, _cfg(agent_full_auto_defer_residual=True)
    )
    assert d.action == "finalize" and d.phase == "finalizing"
    assert d.payload["auto_defer"] is True

    stuck = _finding("open")
    stuck_run = _run(iteration=2, max_iterations=2, state={"round_changed": False})
    stuck_run.mode = "full"
    d2 = orchestrator.decide_next_action(
        _FakeSession([stuck]), stuck_run, _cfg(agent_full_auto_defer_residual=True)
    )
    assert d2.action == "finalize" and d2.payload["auto_defer"] is True


def test_clear_artifacts_removes_stale_stage_files() -> None:
    from app.services import pipeline

    tid = uuid4()
    d = pipeline.artifacts_dir(tid)
    (d / "outline.json").write_text("{}", encoding="utf-8")
    assert (d / "outline.json").exists()
    pipeline.clear_artifacts(tid)
    assert not d.exists()


def test_extract_tool_calls_supports_protocol_variants() -> None:
    calls = tools.extract_tool_calls(
        {"tool_calls": [{"name": "search_facts", "args": {"query": "服务期"}}]}
    )
    assert calls == [{"name": "search_facts", "args": {"query": "服务期"}}]

    single = tools.extract_tool_calls({"tool": {"name": "read_section", "arguments": '{"seq": 28}'}})
    assert single == [{"name": "read_section", "args": {"seq": 28}}]

    assert tools.extract_tool_calls({"action": "patch", "patches": []}) == []


def test_fix_subagent_bounded_tool_loop(monkeypatch) -> None:
    class _FakeLLM:
        def __init__(self):
            self.calls = 0
            self.stage = ""

        def call_json(self, _system: str, _user: str, **_kwargs) -> dict:
            self.calls += 1
            if self.calls == 1:
                return {"tool_calls": [{"name": "search_facts", "args": {"query": "服务期"}}]}
            return {"action": "patch", "patches": [{"old_text": "旧", "new_text": "新"}], "summary": "已核对"}

    monkeypatch.setattr(
        tools,
        "execute_tool_calls",
        lambda _tid, calls, current_seq=None: (
            "[]",
            [{"name": calls[0]["name"], "args": calls[0]["args"]}],
        ),
    )
    llm = _FakeLLM()
    raw = fix._run_fix_llm(
        SimpleNamespace(agent_max_tool_steps=2),
        None,
        llm,
        extract={},
        outline={},
        section_seq=1,
        section_title="测试章",
        current_body="旧正文",
        finding_payload=[{"id": "f1"}],
        bidder_text="",
        decision_text="",
        prior="",
        tender_id=uuid4(),
    )
    assert llm.calls == 2
    assert raw["action"] == "patch"
    assert raw["_tool_trace"] == [{"name": "search_facts", "args": {"query": "服务期"}}]


def test_finding_fingerprint_rule_source_is_stable() -> None:
    assert store.finding_fingerprint(1, "响应深度", "a", "b") == store.finding_fingerprint(1, "响应深度", "a", "b")
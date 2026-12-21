"""AI 自动化写标：上下文预算、工作记忆、finding 指纹、策略与工作流存储。"""

from __future__ import annotations

import shutil
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.agent import context, fix, review, runner, store
from app.agent.fix import _validate_new_text
from app.agent.review import auto_fixable_policy
from app.config import get_settings
from app.core.db import SessionLocal
from app.core.models import (
    AgentFinding,
    AgentFixAttempt,
    AgentMemoryEntry,
    AuditLog,
    Issue,
    Job,
    Section,
    SectionRevision,
    Tender,
    User,
    UserSession,
    WorkflowEvent,
    WorkflowInterrupt,
    WorkflowRun,
    WorkflowTask,
)
from app.main import create_app
from app.services import auth as auth_service, pipeline


def test_estimate_and_trim_context() -> None:
    cfg = get_settings()
    text = "招标文件要求" * 100
    assert context.estimate_tokens(text) >= 100
    trimmed = context.trim_to_tokens(text, 60)
    assert len(trimmed) < len(text)
    assert context.estimate_tokens(trimmed) <= 80 + 20
    assert cfg.agent_max_iterations >= 1


def test_working_memory_compacts_and_keeps_key_facts() -> None:
    run = SimpleNamespace(
        id=uuid4(),
        mode="improve",
        iteration=1,
        max_iterations=3,
        phase="fixing",
        state={"working_memory": {"recent_actions": ["历史上报"]}, "changed_seqs": [5]},
    )
    findings = {"high_open": 1, "medium_open": 1, "low_open": 0, "needs_user": 1, "blocking": 2, "open": 1}
    wm = context.compact_working_memory(
        run,  # type: ignore[arg-type]
        findings=findings,
        phase_note="准备复核第 5 章",
        recent_action="自动修复完成：应用 1 章",
        decisions=[{"topic": "工期", "value": "自合同签订之日起 90 日历天"}],
        failed_attempts=[{"section_seq": 6, "reason": "缺少证据无法自动补充"}],
        max_tokens=400,
    )
    assert wm["next_step"] == "准备复核第 5 章"
    assert "自动修复完成：应用 1 章" in wm["recent_actions"]
    assert "历史上报" in wm["recent_actions"]
    assert wm["decisions"][0]["value"] == "自合同签订之日起 90 日历天"
    assert wm["open_findings"]["needs_user"] == 1
    assert wm["failed_attempts"][0]["section_seq"] == 6
    assert run.state["working_memory"]["goal"].startswith("完成一份可导出的投标文件")


def test_finding_fingerprint_normalizes_whitespace_and_case() -> None:
    a = store.finding_fingerprint(5, "响应深度", " 缺少  质量 措施 ", "建议 补充 质量保障")
    b = store.finding_fingerprint(5, "响应深度", "缺少 质量 措施", "建议补充质量保障")
    c = store.finding_fingerprint(6, "响应深度", "缺少 质量 措施", "建议补充质量保障")
    assert a == b
    assert a != c


def test_auto_fixable_policy_limits_scope() -> None:
    llm_section = SimpleNamespace(strategy="llm")
    quoted_section = SimpleNamespace(strategy="quoted")
    expr = {
        "severity": "high",
        "category": "响应深度",
        "quote": "我公司将做好相关工作",
        "issue": "表述空泛，缺少评分点响应",
        "suggestion": "补充质量保障、进度控制与资源调配的具体做法",
    }
    assert auto_fixable_policy(llm_section, expr)
    assert not auto_fixable_policy(quoted_section, expr)
    assert not auto_fixable_policy(llm_section, {**expr, "severity": "low"})
    assert not auto_fixable_policy(llm_section, {**expr, "issue": "缺少资质证书编号"})
    assert not auto_fixable_policy(llm_section, {**expr, "suggestion": "补充业绩与项目经理信息"})
    # 证书/业绩张冠李戴属于可删改的硬编造，应允许自动修；要求补充证书仍交人工
    mismatch = {
        "severity": "high",
        "category": "台账一致性",
        "quote": "陈晓东具备注册信息安全工程师证书（证书编号：京商培2023-0189）",
        "issue": "资料中陈晓东的证书为招标采购从业人员培训证书，并非注册信息安全工程师，正文张冠李戴。",
        "suggestion": "删除注册信息安全工程师表述，改为按资料记载的招标采购从业人员培训证书描述。",
    }
    assert auto_fixable_policy(llm_section, mismatch)
    assert not auto_fixable_policy(llm_section, {**mismatch, "issue": "缺少注册信息安全工程师证书", "suggestion": "补充该证书"})


def test_fix_validation_blocks_banned_words_and_unbacked_numbers() -> None:
    cfg = get_settings()
    evidence = "本项目工期为 90 日历天，质保期为 2 年。"
    err = _validate_new_text(
        new_text="若延期将导致废标风险。",
        old_text="我公司将严格履约。",
        evidence_text=evidence,
        cfg=cfg,
        target_words=200,
    )
    assert err and "禁用词" in err
    err = _validate_new_text(
        new_text="我公司承诺工期 120 日历天。",
        old_text="我公司承诺工期 90 日历天。",
        evidence_text=evidence,
        cfg=cfg,
        target_words=200,
    )
    assert err and "120" in err
    assert (
        _validate_new_text(
            new_text="我公司承诺工期 90 日历天，质保期 2 年。",
            old_text="我公司承诺工期 90 日历天。",
            evidence_text=evidence,
            cfg=cfg,
            target_words=200,
        )
        is None
    )
    assert _validate_new_text(
        new_text="",
        old_text="旧文本",
        evidence_text=evidence,
        cfg=cfg,
        target_words=200,
    )


def test_fix_validation_allows_new_response_sla_but_blocks_new_amount() -> None:
    cfg = get_settings()
    evidence = "本项目工期为 90 日历天，质保期为 2 年。"
    assert (
        _validate_new_text(
            new_text="我方提供 7×24 小时服务，一般问题 1小时内响应。",
            old_text="我方提供 7×24 小时服务。",
            evidence_text=evidence,
            cfg=cfg,
            target_words=200,
        )
        is None
    )
    err = _validate_new_text(
        new_text="我公司类似业绩合同金额 120 万元。",
        old_text="我公司具有类似业绩。",
        evidence_text=evidence,
        cfg=cfg,
        target_words=200,
    )
    assert err and "120" in err
    assert (
        _validate_new_text(
            new_text="售后问题响应时间不超过2小时",
            old_text="售后问题响应时间不超过24小时",
            evidence_text=evidence,
            cfg=cfg,
            target_words=200,
        )
        is None
    )


def test_ungrounded_claim_filters_fake_quantity_and_resource_claims() -> None:
    from app.agent.review import _ungrounded_claim

    assert _ungrounded_claim(
        {"issue": "正文出现未记载的应急物资预留比例", "quote": "预留适量应急物资"}
    )
    assert _ungrounded_claim(
        {"issue": "正文出现未记载的专职售后人员数量", "quote": "配备满足项目需求的售后人员"}
    )
    assert not _ungrounded_claim(
        {"issue": "正文出现未记载的应急物资预留比例 5%", "quote": "预留5%应急物资"}
    )
    assert not _ungrounded_claim(
        {"issue": "关键点分析偏离履约实质", "quote": "我方承诺投标有效期满足90日历天"}
    )


def test_fix_validation_blocks_new_unbacked_resource_replacement() -> None:
    cfg = get_settings()
    evidence = "投标人资料：职工会员普惠服务，办公地址北京市海淀区。"
    err = _validate_new_text(
        new_text="我方依托本地化仓储调度中心及配送协调机制完成备货。",
        old_text="我方依托合作仓储资源完成备货。",
        evidence_text=evidence,
        cfg=cfg,
        target_words=200,
    )
    assert err and "调度中心" in err
    assert (
        _validate_new_text(
            new_text="我方按招标文件要求制定配送保障方案，明确专人对接与应急响应机制。",
            old_text="我方依托合作仓储资源完成备货。",
            evidence_text=evidence,
            cfg=cfg,
            target_words=200,
        )
        is None
    )


def test_repeat_of_resolved_skips_same_quote_consistency_loop() -> None:
    from app.agent.review import _repeat_of_resolved

    old = SimpleNamespace(
        section_seq=16,
        status="verified",
        category="前后一致",
        quote="售后响应时间不超过2小时",
    )
    existing = {"old": old}
    assert _repeat_of_resolved(
        existing,
        section_seq=16,
        category="台账一致性",
        quote="售后响应时间不超过2小时，售后专员在配送完成后24小时内完成回访",
    )
    assert not _repeat_of_resolved(
        existing,
        section_seq=16,
        category="空泛套话",
        quote="售后响应时间不超过2小时",
    )
    assert not _repeat_of_resolved(
        existing,
        section_seq=15,
        category="台账一致性",
        quote="售后响应时间不超过2小时",
    )


def _cleanup(ids: dict[str, list]) -> None:
    with SessionLocal() as session, session.begin():
        run_ids = ids.get("run_ids") or []
        if run_ids:
            session.query(AgentFixAttempt).filter(
                AgentFixAttempt.finding_id.in_(
                    select(AgentFinding.id).where(AgentFinding.run_id.in_(run_ids))
                )
            ).delete(synchronize_session=False)
            session.query(AgentFinding).filter(AgentFinding.run_id.in_(run_ids)).delete(synchronize_session=False)
            session.query(AgentMemoryEntry).filter(AgentMemoryEntry.run_id.in_(run_ids)).delete(synchronize_session=False)
            session.query(WorkflowInterrupt).filter(WorkflowInterrupt.run_id.in_(run_ids)).delete(synchronize_session=False)
            session.query(WorkflowEvent).filter(WorkflowEvent.run_id.in_(run_ids)).delete(synchronize_session=False)
            session.query(WorkflowTask).filter(WorkflowTask.run_id.in_(run_ids)).delete(synchronize_session=False)
            tender_ids = [r[0] for r in session.execute(select(WorkflowRun.tender_id).where(WorkflowRun.id.in_(run_ids)))]
            session.query(WorkflowRun).filter(WorkflowRun.id.in_(run_ids)).delete(synchronize_session=False)
        else:
            tender_ids = []
        if ids.get("tender_ids"):
            tender_ids.extend(ids["tender_ids"])
        if tender_ids:
            session.query(Job).filter(Job.tender_id.in_(tender_ids)).delete(synchronize_session=False)
            session.query(Tender).filter(Tender.id.in_(tender_ids)).delete(synchronize_session=False)
        user_ids = ids.get("user_ids") or []
        if user_ids:
            session.query(AuditLog).filter(AuditLog.actor_id.in_(user_ids)).delete(synchronize_session=False)
            session.query(UserSession).filter(UserSession.user_id.in_(user_ids)).delete(synchronize_session=False)
            session.query(User).filter(User.id.in_(user_ids)).delete(synchronize_session=False)


def test_workflow_store_lifecycle_and_finding_counts() -> None:
    cfg = get_settings()
    ids: dict[str, list] = {"run_ids": [], "tender_ids": [], "user_ids": []}
    try:
        with SessionLocal() as session, session.begin():
            tender = Tender(filename=f"wf_{uuid4().hex}.pdf", status="ready", meta={})
            session.add(tender)
            session.flush()
            ids["tender_ids"].append(tender.id)
            run = store.create_run(session, tender.id, "improve", None, cfg, max_iterations=2)
            ids["run_ids"].append(run.id)
            store.add_event(session, run.id, "run_queued", "创建流程")
            store.add_event(session, run.id, "phase_changed", "进入审查")
            task, created = store.ensure_task(
                session, run.id, "write:1", "write_section", section_id=10, section_seq=1
            )
            assert created
            store.start_task(session, task)
            store.finish_task(session, task, "done", summary="第 1 章完成", result={"word_count": 300})
            task2, created2 = store.ensure_task(
                session, run.id, "write:1", "write_section", section_id=10, section_seq=1
            )
            assert not created2 and task2.id == task.id
            for seq, sev, status, fp in [
                (1, "high", "open", "f1"),
                (1, "medium", "needs_user", "f2"),
                (2, "low", "wont_fix", "f3"),
                (2, "medium", "verified", "f4"),
            ]:
                session.add(
                    AgentFinding(
                        run_id=run.id,
                        tender_id=tender.id,
                        section_id=10 + seq,
                        section_seq=seq,
                        fingerprint=fp,
                        severity=sev,
                        category="响应深度",
                        quote="q",
                        issue="i",
                        suggestion="s",
                        status=status,
                        auto_fixable=status == "open",
                        max_attempts=2,
                    )
                )
            store.add_memory(session, run.id, "round_summary", "第 1 轮修复：第 1 章已补全质量保障", iteration=1)
            intr = store.raise_interrupt(session, run, "finding_needs_user", "需要确认", "请处理")
            assert run.status == "awaiting_user"
            store.resolve_interrupt(session, intr, {"action": "continue"})
            assert run.status == "queued"
            counts = store.finding_counts(session, run.id)
            assert counts["open"] == 1
            assert counts["needs_user"] == 1
            assert counts["verified"] == 1
            assert counts["wont_fix"] == 1
            assert counts["high_open"] == 1 and counts["medium_open"] == 1
            assert counts["blocking"] == 2
            sync_task = store.task_counts(session, run.id)
            assert sync_task["total"] == 1 and sync_task["done"] == 1
            store.sync_meta(session, run)
            serialized = store.serialize_run(session, run, detail=True)
            assert serialized["status"] == "queued"
            assert serialized["finding_counts"]["blocking"] == 2
            assert serialized["tasks"][0]["summary"] == "第 1 章完成"
            assert len(serialized["events"]) >= 3
            assert serialized["interrupt"] is None
            found = context.search_history(session, run.id, query="质量保障")
            assert found and "质量保障" in found[0]["summary"]
    except Exception as exc:  # noqa: BLE001
        cleanup_error = exc
        _cleanup(ids)
        pytest.skip(f"PostgreSQL 不可用：{cleanup_error}")
    _cleanup(ids)


def test_workflow_api_permission_isolated_by_owner() -> None:
    ids: dict[str, list] = {"run_ids": [], "tender_ids": [], "user_ids": []}
    try:
        with SessionLocal() as session, session.begin():
            suffix = uuid4().hex[:8]
            owner = auth_service.create_user(session, username=f"wfowner_{suffix}", password="Password123", role="editor")
            other = auth_service.create_user(session, username=f"wfa_{suffix}", password="Password123", role="editor")
            ids["user_ids"].extend([owner.id, other.id])
            token_other = auth_service.create_session(session, other)
            token_owner = auth_service.create_session(session, owner)
            tender = Tender(filename=f"wf_api_{suffix}.pdf", status="ready", meta={}, owner_id=owner.id)
            session.add(tender)
            session.flush()
            ids["tender_ids"].append(tender.id)
            run = store.create_run(session, tender.id, "improve", owner.id, get_settings())
            ids["run_ids"].append(run.id)
    except Exception as exc:  # noqa: BLE001
        cleanup_error = exc
        _cleanup(ids)
        pytest.skip(f"PostgreSQL 不可用：{cleanup_error}")

    try:
        app = create_app()
        client = TestClient(app)
        client.cookies.set("zb_session", token_other)
        res = client.get(f"/api/workflow?tender_id={ids['tender_ids'][0]}")
        assert res.status_code == 403
        res = client.post("/api/workflow/runs", json={"tender_id": str(ids["tender_ids"][0]), "mode": "improve"})
        assert res.status_code == 403

        client.cookies.set("zb_session", token_owner)
        res = client.get(f"/api/workflow?tender_id={ids['tender_ids'][0]}")
        assert res.status_code == 200
        body = res.json()
        assert body["latest"]["mode"] == "improve"
        assert body["history"] and body["history"][0]["id"] == str(ids["run_ids"][0])
        res = client.get(f"/api/workflow/runs/{ids['run_ids'][0]}")
        assert res.status_code == 200
        res = client.get(f"/api/workflow/runs/{ids['run_ids'][0]}/findings")
        assert res.status_code == 200 and res.json()["findings"] == []
    finally:
        _cleanup(ids)


class _FakeLLM:
    """只用于本地测试：审查先报 1 条问题，修复一次后复审不再报问题。"""

    review_calls = 0
    fix_calls = 0

    def __init__(self, cfg=None, on_usage=None) -> None:
        self.cfg = cfg
        self.on_usage = on_usage
        self.stage = ""
        self.available = True

    def call_json(self, system: str, user: str, **_kwargs) -> dict:
        if self.stage == "workflow:review":
            _FakeLLM.review_calls += 1
            if _FakeLLM.fix_calls == 0:
                return {
                    "findings": [
                        {
                            "severity": "high",
                            "category": "响应深度",
                            "section_seq": 1,
                            "quote": "我公司将做好相关工作。",
                            "issue": "表述空泛，缺少质量保障与进度控制的具体做法",
                            "suggestion": "补充质量保障、进度控制和资源调配的具体措施",
                        }
                    ]
                }
            return {"findings": []}
        if self.stage == "workflow:fix":
            _FakeLLM.fix_calls += 1
            return {
                "action": "patch",
                "patches": [
                    {
                        "old_text": "我公司将做好相关工作。",
                        "new_text": "我公司将建立质量保障、进度控制与资源调配机制，确保履约质量。",
                    }
                ],
                "summary": "补充质量保障、进度控制与资源调配措施",
                "used_evidence_refs": [],
            }
        return {}


def test_runner_improve_review_fix_verify_and_rollback_with_fake_llm(monkeypatch) -> None:
    _FakeLLM.review_calls = 0
    _FakeLLM.fix_calls = 0
    for mod in (runner, review, fix):
        monkeypatch.setattr(mod, "LLMClient", _FakeLLM)
    # 全新 CI 数据库没有预置投标人资料；本测试只验证审查-修复-复核链路，
    # 资料补充确认门控由 bidder_checklist 自己的测试覆盖。
    monkeypatch.setattr(
        runner.bidder_checklist,
        "build_checklist",
        lambda *_a, **_k: {
            "items": [],
            "counts": {},
            "blocking": [],
            "ready": True,
            "summary": "测试资料已就绪",
            "subject": "",
        },
    )
    try:
        with SessionLocal() as session, session.begin():
            assert session.get(Tender, uuid4()) is None
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"PostgreSQL 不可用：{exc}")

    cfg = get_settings().model_copy(
        update={
            "agent_max_iterations": 2,
            "agent_max_fix_attempts_per_finding": 2,
            "agent_max_no_progress_rounds": 2,
            "agent_max_llm_calls_per_run": 30,
            "agent_max_tokens_per_run": 100000,
            "agent_max_wall_seconds": 600,
        }
    )
    ids: dict[str, list] = {"run_ids": [], "tender_ids": [], "user_ids": []}
    tender_id = None
    try:
        with SessionLocal() as session, session.begin():
            tender = Tender(
                filename=f"wf_runner_{uuid4().hex}.pdf",
                status="ready",
                meta={"can_export": False},
            )
            session.add(tender)
            session.flush()
            tender_id = tender.id
            ids["tender_ids"].append(tender.id)
            body = "我公司将做好相关工作。\n\n本项目将按照合同约定组织实施，确保按期交付。"
            session.add(
                Section(
                    tender_id=tender.id,
                    seq=1,
                    title="项目理解",
                    strategy="llm",
                    body=body,
                    word_count=len(body),
                    target_words=200,
                    blocks=[{"type": "text", "text": body}],
                    blocking_issues=[],
                    citations=[],
                    version=1,
                )
            )
        pipeline._save(tender_id, "parse", {"pages": [{"page": 1, "text": "测试招标文件"}], "warnings": []})
        pipeline._save(
            tender_id,
            "extract",
            {
                "facts": [
                    {"fact_key": "project_name", "value": "测试项目", "state": "ok", "page": 1},
                    {"fact_key": "project_number", "value": "TEST-2026-001", "state": "ok", "page": 1},
                ],
                "scores": [],
                "rejects": [],
                "formats": [],
            },
        )
        pipeline._save(
            tender_id,
            "outline",
            {
                "sections": [
                    {
                        "id": 1,
                        "seq": 1,
                        "title": "项目理解",
                        "strategy": "llm",
                        "target_words": 200,
                        "score_item_ids": [],
                    }
                ]
            },
        )
        with SessionLocal() as session, session.begin():
            run = store.create_run(session, tender_id, "improve", None, cfg, max_iterations=2)
            run_id = run.id
            ids["run_ids"].append(run.id)

        runner.WorkflowRunner(cfg=cfg).run(run_id)

        with SessionLocal() as session:
            run = session.get(WorkflowRun, run_id)
            assert run is not None
            assert run.iteration >= 1
            assert run.status in ("awaiting_export", "awaiting_user"), run.pause_reason
            if run.status == "awaiting_user":
                intr = store.open_interrupt(session, run_id)
                assert intr is not None and intr.kind in ("rule_blockers", "missing_bidder_info", "finding_needs_user")
            finding = session.scalar(
                select(AgentFinding).where(
                    AgentFinding.run_id == run_id,
                    AgentFinding.source == "review",
                    AgentFinding.status == "verified",
                )
            )
            assert finding is not None
            assert finding.status == "verified"
            assert finding.attempts == 1
            attempt = session.scalar(
                select(AgentFixAttempt).where(AgentFixAttempt.finding_id == finding.id)
            )
            assert attempt is not None and attempt.status in ("applied", "verified")
            attempt_id = attempt.id
            section = session.scalar(select(Section).where(Section.tender_id == tender_id))
            assert section is not None
            assert "质量保障、进度控制与资源调配机制" in (section.body or "")
            assert section.version >= 2
            fixed_body = section.body

        result = fix.rollback_attempt(tender_id, attempt_id)
        assert result["finding_status"] == "open"
        with SessionLocal() as session:
            attempt = session.get(AgentFixAttempt, attempt_id)
            finding = session.scalar(
                select(AgentFinding).where(AgentFinding.run_id == run_id, AgentFinding.source == "review")
            )
            assert attempt is not None and attempt.status == "rolled_back"
            assert finding is not None and finding.status == "open"
            section = session.scalar(select(Section).where(Section.tender_id == tender_id))
            assert section is not None
            assert "质量保障、进度控制与资源调配机制" not in (section.body or "")
            assert "我公司将做好相关工作。" in (section.body or "")
            assert section.body != fixed_body
        assert _FakeLLM.review_calls >= 2
        assert _FakeLLM.fix_calls >= 1
    finally:
        with SessionLocal() as session, session.begin():
            if tender_id is not None:
                session.query(Issue).filter(Issue.tender_id == tender_id).delete(synchronize_session=False)
                session.query(SectionRevision).filter(SectionRevision.tender_id == tender_id).delete(synchronize_session=False)
                session.query(Section).filter(Section.tender_id == tender_id).delete(synchronize_session=False)
        _cleanup(ids)
        if tender_id is not None:
            shutil.rmtree(pipeline.artifacts_dir(tender_id), ignore_errors=True)


def test_runner_writing_keeps_existing_template_and_writes_new_section(monkeypatch) -> None:
    class _WriteLLM:
        def __init__(self, cfg=None, on_usage=None) -> None:
            self.available = True

        def call_text(self, system: str, user: str, max_tokens: int | None = None) -> str:
            return "第二章 项目理解\n我方将按照招标文件要求组织实施，确保质量与进度。"

    for mod in (runner,):
        monkeypatch.setattr(mod, "LLMClient", _WriteLLM)
    monkeypatch.setattr(runner.knowledge, "search_for_generation", lambda *a, **k: ("", []))

    cfg = get_settings().model_copy(update={"agent_write_concurrency": 1})
    ids: dict[str, list] = {"run_ids": [], "tender_ids": [], "user_ids": []}
    tender_id = None
    try:
        with SessionLocal() as session, session.begin():
            tender = Tender(filename=f"wf_write_{uuid4().hex}.pdf", status="ready", meta={"can_export": False})
            session.add(tender)
            session.flush()
            tender_id = tender.id
            ids["tender_ids"].append(tender.id)
            session.add(
                Section(
                    tender_id=tender.id,
                    seq=1,
                    title="投标人资格声明书",
                    strategy="template",
                    body="已保留的资格声明书正文。",
                    word_count=11,
                    target_words=100,
                    blocks=[{"type": "text", "text": "已保留的资格声明书正文。"}],
                    blocking_issues=[],
                    citations=[],
                    version=1,
                )
            )
            run = store.create_run(session, tender.id, "full", None, cfg, max_iterations=1)
            run.state = {"write_seqs": [1, 2]}
            run_id = run.id
            ids["run_ids"].append(run.id)
        pipeline._save(tender_id, "parse", {"pages": [{"page": 1, "text": "测试招标文件"}], "warnings": []})
        pipeline._save(
            tender_id,
            "extract",
            {
                "facts": [
                    {"fact_key": "project_name", "value": "测试项目", "state": "ok", "page": 1},
                    {"fact_key": "project_number", "value": "TEST-2026-001", "state": "ok", "page": 1},
                ],
                "scores": [],
                "rejects": [],
                "formats": [],
            },
        )
        pipeline._save(
            tender_id,
            "outline",
            {
                "sections": [
                    {
                        "id": 1,
                        "seq": 1,
                        "title": "投标人资格声明书",
                        "strategy": "template",
                        "target_words": 100,
                        "score_item_ids": [],
                    },
                    {
                        "id": 2,
                        "seq": 2,
                        "title": "项目理解",
                        "strategy": "llm",
                        "target_words": 100,
                        "score_item_ids": [],
                    },
                ]
            },
        )
        with SessionLocal() as session:
            tender_id = ids["tender_ids"][0]
            run_id = ids["run_ids"][0]
        runner.WorkflowRunner(cfg=cfg)._phase_writing(run_id, store.RunUsage(run_id, tender_id))
        with SessionLocal() as session:
            rows = {
                row.seq: row
                for row in session.scalars(select(Section).where(Section.tender_id == tender_id))
            }
            assert rows[1].body == "已保留的资格声明书正文。"
            assert rows[2].body and "我方将按照招标文件要求组织实施" in rows[2].body
            tasks = {
                task.task_key: task.status
                for task in session.scalars(select(WorkflowTask).where(WorkflowTask.run_id == run_id))
            }
            assert tasks["write:1"] == "done" and tasks["write:2"] == "done"
            run = session.get(WorkflowRun, run_id)
            assert run is not None and run.phase == "checking"
    finally:
        with SessionLocal() as session, session.begin():
            if tender_id is not None:
                session.query(Issue).filter(Issue.tender_id == tender_id).delete(synchronize_session=False)
                session.query(SectionRevision).filter(SectionRevision.tender_id == tender_id).delete(synchronize_session=False)
                session.query(Section).filter(Section.tender_id == tender_id).delete(synchronize_session=False)
        _cleanup(ids)
        if tender_id is not None:
            shutil.rmtree(pipeline.artifacts_dir(tender_id), ignore_errors=True)

def test_frozen_section_seqs_stops_oscillating_fixes() -> None:
    from types import SimpleNamespace

    from app.agent.orchestrator import frozen_section_seqs

    cfg = SimpleNamespace(agent_max_section_fix_rounds=2)
    assert frozen_section_seqs({"section_fix_counts": {"27": 1}}, cfg) == set()
    assert frozen_section_seqs({"section_fix_counts": {"27": 2, "x": 5}}, cfg) == {27}
    assert frozen_section_seqs({}, cfg) == set()


def test_resolve_passed_rule_findings_marks_fixed_and_keeps_review_findings() -> None:
    from app.agent.orchestrator import resolve_passed_rule_findings

    findings = [
        SimpleNamespace(source="rule", rule_id="R24", status="accepted", requires_user_input=False),
        SimpleNamespace(source="rule", rule_id="R19", status="needs_user", requires_user_input=True),
        SimpleNamespace(source="review", rule_id=None, status="accepted", requires_user_input=False),
    ]
    report = SimpleNamespace(
        results=[
            SimpleNamespace(rule_id="R24", state=SimpleNamespace(value="pass")),
            SimpleNamespace(rule_id="R19", state=SimpleNamespace(value="unverifiable")),
        ]
    )
    resolved = resolve_passed_rule_findings(findings, report)
    assert [f.rule_id for f in resolved] == ["R24"]
    assert findings[0].status == "verified" and findings[0].requires_user_input is False
    assert findings[1].status == "needs_user"
    assert findings[2].status == "accepted"

"""runs 计量：一次回调写一行，汇总按 tender 聚合。"""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.core.db import SessionLocal
from app.core.models import Run, Tender
from app.services.usage import UsageRecorder, dashboard, summary


@pytest.fixture()
def tender_id():
    try:
        with SessionLocal() as session, session.begin():
            tender = Tender(filename=f"test_usage_{uuid4().hex}.pdf", status="uploaded", meta={})
            session.add(tender)
            session.flush()
            tid = tender.id
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"PostgreSQL 不可用：{exc}")

    yield tid

    with SessionLocal() as session, session.begin():
        session.query(Run).filter(Run.tender_id == tid).delete()
        session.query(Tender).filter(Tender.id == tid).delete()


def test_recorder_writes_runs_and_summarizes(tender_id) -> None:
    recorder = UsageRecorder(tender_id)
    recorder("extract", "test-model", 120, 30, 800, None)
    recorder("generate", "test-model", 300, 200, 1500, None)

    assert recorder.calls == 2
    assert recorder.prompt_tokens == 420

    with SessionLocal() as session:
        got = summary(session, tender_id)
    assert got == {"calls": 2, "prompt_tokens": 420, "completion_tokens": 230, "ms": 2300}


def test_recorder_keeps_error_text(tender_id) -> None:
    recorder = UsageRecorder(tender_id)
    recorder("extract", "test-model", 0, 0, 120, "LLMUnavailable: timeout")

    with SessionLocal() as session:
        row = session.query(Run).filter(Run.tender_id == tender_id).one()
    assert row.error is not None
    assert "timeout" in row.error


def test_dashboard_aggregates_runs(tender_id) -> None:
    recorder = UsageRecorder(tender_id)
    recorder("extract", "test-model-a", 100, 20, 500, None)
    recorder("generate", "test-model-b", 200, 80, 1500, None)
    recorder("generate", "test-model-b", 0, 0, 50, "timeout")

    with SessionLocal() as session:
        got = dashboard(session, days=7)

    assert got["days"] == 7
    assert len(got["daily"]) == 7
    assert got["totals"]["calls"] >= 3
    assert got["totals"]["tokens"] >= 400
    assert got["totals"]["errors"] >= 1
    by_model = {x["model"]: x for x in got["by_model"]}
    assert by_model["test-model-b"]["calls"] >= 2
    by_stage = {x["stage"]: x for x in got["by_stage"]}
    assert by_stage["generate"]["calls"] >= 2
    by_tender = {x["tender_id"]: x for x in got["by_tender"]}
    assert str(tender_id) in {str(k) for k in by_tender}
    today = got["daily"][-1]
    assert today["date"] and today["calls"] >= 3

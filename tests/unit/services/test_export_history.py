"""导出历史：删除单条与一键清理。用真实 PG 和真实导出目录，跑完清理。"""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest

from app.config import get_settings
from app.core.db import SessionLocal
from app.core.models import Job, Tender
from app.services import pipeline


@pytest.fixture()
def tender_id():
    try:
        with SessionLocal() as session, session.begin():
            tender = Tender(filename=f"test_history_{uuid4().hex}.pdf", status="uploaded", meta={})
            session.add(tender)
            session.flush()
            tid = tender.id
    except Exception as exc:  # noqa: BLE001 - 没起 PG 时跳过
        pytest.skip(f"PostgreSQL 不可用：{exc}")

    yield tid

    cfg = get_settings()
    for path in cfg.export_dir.glob(f"{tid}-*.docx"):
        path.unlink(missing_ok=True)
    with SessionLocal() as session, session.begin():
        session.query(Job).filter(Job.tender_id == tid).delete()
        session.query(Tender).filter(Tender.id == tid).delete()


def _make_exports(tender_id, count: int) -> list[Path]:
    cfg = get_settings()
    cfg.ensure_dirs()
    paths: list[Path] = []
    for i in range(count):
        path = cfg.export_dir / f"{tender_id}-20261214-101{i:02d}0.docx"
        path.write_bytes(b"x" * (10 + i))
        pipeline.record_export(tender_id, path, with_toc=False, verify=False)
        paths.append(path)
    return paths


def _meta(tender_id) -> dict:
    with SessionLocal() as session:
        tender = session.get(Tender, tender_id)
        assert tender is not None
        return dict(tender.meta or {})


def test_remove_latest_shifts_last_export(tender_id) -> None:
    first, second = _make_exports(tender_id, 2)
    assert _meta(tender_id)["last_export"]["file"] == second.name

    result = pipeline.remove_export(tender_id, second.name)

    assert result["removed"] is True
    assert result["count"] == 1
    assert result["last_export"]["file"] == first.name
    assert not second.exists()
    assert first.exists()
    meta = _meta(tender_id)
    assert meta["last_export"]["file"] == first.name
    assert [h["file"] for h in meta["export_history"]] == [first.name]


def test_remove_unknown_file_is_noop(tender_id) -> None:
    _make_exports(tender_id, 1)
    result = pipeline.remove_export(tender_id, "not-registered.docx")
    assert result["removed"] is False
    assert result["count"] == 1


def test_remove_clears_stale_check_evidence(tender_id) -> None:
    first, second = _make_exports(tender_id, 2)
    with SessionLocal() as session, session.begin():
        tender = session.get(Tender, tender_id)
        tender.meta = {
            **(tender.meta or {}),
            "export_check": {"at": "2026-12-14", "file": second.name, "ok": True},
        }

    pipeline.remove_export(tender_id, second.name)

    meta = _meta(tender_id)
    assert "export_check" not in meta, "删掉被核对的那份成品后，页码证据必须一起清掉"
    assert meta["last_export"]["file"] == first.name


def test_prune_keeps_latest_only(tender_id) -> None:
    paths = _make_exports(tender_id, 3)
    result = pipeline.prune_export_history(tender_id, keep=1)

    assert result["removed"] == 2
    assert result["count"] == 1
    assert result["last_export"]["file"] == paths[-1].name
    assert paths[-1].exists()
    assert not paths[0].exists() and not paths[1].exists()
    assert [h["file"] for h in _meta(tender_id)["export_history"]] == [paths[-1].name]


def test_prune_all_clears_everything(tender_id) -> None:
    first, second = _make_exports(tender_id, 2)
    with SessionLocal() as session, session.begin():
        tender = session.get(Tender, tender_id)
        tender.meta = {
            **(tender.meta or {}),
            "export_check": {"at": "2026-12-14", "file": second.name, "ok": True},
        }

    result = pipeline.prune_export_history(tender_id, keep=0)

    assert result["removed"] == 2
    assert result["count"] == 0
    assert result["last_export"] is None
    assert not first.exists() and not second.exists()
    meta = _meta(tender_id)
    assert meta["export_history"] == []
    assert meta["last_export"] is None
    assert "export_check" not in meta


def test_record_export_does_not_delete_self_check_report(tender_id) -> None:
    cfg = get_settings()
    cfg.ensure_dirs()
    report = cfg.export_dir / f"{tender_id}-check.docx"
    report.write_bytes(b"self-check")
    try:
        path = cfg.export_dir / f"{tender_id}-20261214-130000.docx"
        path.write_bytes(b"export")
        pipeline.record_export(tender_id, path, with_toc=False, verify=False)
        assert report.exists(), "登记导出成品时不能误删项目自查表"
    finally:
        report.unlink(missing_ok=True)

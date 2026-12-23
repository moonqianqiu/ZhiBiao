"""项目的删除、回收站与恢复。

页面上的"删除"只打上 ``deleted_at``：库行、章节、成品、模板全部原样留着，
随时能恢复（代价是文件继续占磁盘）；只有回收站里的"彻底删除"才会清盘。
"""

from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.db import SessionLocal
from app.core.models import Job, Tender
from app.core.repo import reset_pipeline
from app.export.template_store import template_path
from app.services.pipeline import artifacts_dir

ACTIVE = ("pending", "running")


class TenderBusy(Exception):
    """项目还有排队或运行中的任务，拒绝删除。"""


def _drop(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    elif path.exists():
        path.unlink(missing_ok=True)


def pdf_path_for(tender: Tender | None, cfg: Settings | None = None) -> Path | None:
    """解析项目原始 PDF 路径：优先 meta.pdf_path，旧项目回退到 upload_dir/{id}.pdf。

    空字符串会变成 ``Path(".")``（当前目录），既绕开存在性校验也可能把目录当文件传下去；
    这里统一返回 None 表示没有可用路径，由调用方用 ``is_file()`` 判定。
    """
    if tender is None:
        return None
    settings = cfg or get_settings()
    raw = str((tender.meta or {}).get("pdf_path") or "").strip()
    return Path(raw) if raw else settings.upload_dir / f"{tender.id}.pdf"


def _assert_idle(session: Session, tender_id: UUID) -> None:
    active = session.scalar(
        select(Job.id).where(Job.tender_id == tender_id, Job.status.in_(ACTIVE)).limit(1)
    )
    if active is not None:
        raise TenderBusy("项目还有任务在排队或运行，等它结束再删")


def soft_delete_tender(tender_id: UUID) -> bool:
    """把项目放进回收站（不碰磁盘）；返回 False 表示不存在或已在回收站。"""
    with SessionLocal() as session, session.begin():
        tender = session.get(Tender, tender_id)
        if tender is None or tender.deleted_at is not None:
            return False
        _assert_idle(session, tender_id)
        tender.deleted_at = datetime.now(timezone.utc)
    return True


def restore_tender(tender_id: UUID) -> bool:
    """从回收站恢复；返回 False 表示项目不存在或本来就不在回收站。"""
    with SessionLocal() as session, session.begin():
        tender = session.get(Tender, tender_id)
        if tender is None or tender.deleted_at is None:
            return False
        tender.deleted_at = None
    return True


def tender_disk_bytes(tender_id: UUID) -> int:
    """项目当前占用的磁盘字节：上传 PDF、附件、成品、artifacts、公司模板。"""
    cfg = get_settings()
    total = 0
    meta_pdf: Path | None = None
    with SessionLocal() as session:
        tender = session.get(Tender, tender_id)
        if tender is not None:
            meta_pdf = pdf_path_for(tender, cfg)
    paths: list[Path | None] = [
        meta_pdf,
        cfg.upload_dir / f"{tender_id}.ocr.json",
        cfg.export_dir / f"{tender_id}.docx",
        *cfg.export_dir.glob(f"{tender_id}-*.docx"),
        template_path(tender_id),
    ]
    for path in paths:
        if path is not None and path.is_file():
            total += path.stat().st_size
    artifacts = artifacts_dir(tender_id)
    if artifacts.is_dir():
        total += sum(p.stat().st_size for p in artifacts.rglob("*") if p.is_file())
    fills = cfg.fill_image_dir / str(tender_id)
    if fills.is_dir():
        total += sum(p.stat().st_size for p in fills.rglob("*") if p.is_file())
    docs = cfg.upload_dir / "docs" / str(tender_id)
    if docs.is_dir():
        total += sum(p.stat().st_size for p in docs.rglob("*") if p.is_file())
    return total


def purge_tender(tender_id: UUID) -> bool:
    """彻底删除项目及其全部产物；返回 False 表示项目不存在。

    先把库删干净再动磁盘：万一文件删失败，最多留几个孤儿文件，不会出现
    "库里有记录、产物没了"的半死状态。
    """
    cfg = get_settings()
    with SessionLocal() as session, session.begin():
        tender = session.get(Tender, tender_id)
        if tender is None:
            return False
        _assert_idle(session, tender_id)
        pdf = pdf_path_for(tender, cfg)
        reset_pipeline(session, tender_id)
        session.execute(delete(Job).where(Job.tender_id == tender_id))
        session.delete(tender)

    upload_root = cfg.upload_dir.resolve()
    if pdf is not None and pdf.is_file() and pdf.resolve().parent == upload_root:
        pdf.unlink(missing_ok=True)
    ocr_cache = cfg.upload_dir / f"{tender_id}.ocr.json"
    if ocr_cache.is_file() and ocr_cache.resolve().parent == upload_root:
        ocr_cache.unlink(missing_ok=True)
    (cfg.export_dir / f"{tender_id}.docx").unlink(missing_ok=True)
    for path in cfg.export_dir.glob(f"{tender_id}-*.docx"):
        path.unlink(missing_ok=True)
    _drop(artifacts_dir(tender_id))
    _drop(cfg.fill_image_dir / str(tender_id))
    _drop(cfg.upload_dir / "docs" / str(tender_id))
    _drop(template_path(tender_id))
    return True

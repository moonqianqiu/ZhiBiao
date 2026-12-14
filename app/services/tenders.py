"""项目删除：给维护脚本与自动化测试用。

页面不暴露删除入口——删项目不可逆，误点一次章节、台账、成品就全没了。
接口层会先挡掉"还有任务在跑"的情况，再由这里清库和磁盘。
"""

from __future__ import annotations

import shutil
from pathlib import Path
from uuid import UUID

from sqlalchemy import delete, select

from app.config import get_settings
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


def delete_tender(tender_id: UUID) -> bool:
    """删除项目及其全部产物；返回 False 表示项目不存在。

    先把库删干净再动磁盘：万一文件删失败，最多留几个孤儿文件，不会出现
    "库里有记录、产物没了"的半死状态。
    """
    cfg = get_settings()
    with SessionLocal() as session, session.begin():
        tender = session.get(Tender, tender_id)
        if tender is None:
            return False
        active = session.scalar(
            select(Job.id).where(Job.tender_id == tender_id, Job.status.in_(ACTIVE)).limit(1)
        )
        if active is not None:
            raise TenderBusy("项目还有任务在排队或运行，等它结束再删")
        pdf = Path(str((tender.meta or {}).get("pdf_path") or ""))
        reset_pipeline(session, tender_id)
        session.execute(delete(Job).where(Job.tender_id == tender_id))
        session.delete(tender)

    upload_root = cfg.upload_dir.resolve()
    if pdf.exists() and pdf.resolve().parent == upload_root:
        pdf.unlink(missing_ok=True)
    (cfg.export_dir / f"{tender_id}.docx").unlink(missing_ok=True)
    for path in cfg.export_dir.glob(f"{tender_id}-*.docx"):
        path.unlink(missing_ok=True)
    _drop(artifacts_dir(tender_id))
    _drop(template_path(tender_id))
    return True

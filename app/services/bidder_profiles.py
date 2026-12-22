"""投标人资料多份与项目绑定：统一的解析、权限与复制逻辑。"""

from __future__ import annotations

import copy
import uuid
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.models import BidderProfile, Tender, User
from app.services.auth import Actor

DEFAULT_NAME = "默认投标人资料"
DEFAULT_PROFILE_ID = 1


def is_default_profile(row_or_id: BidderProfile | int | None) -> bool:
    """内置默认资料固定为 id=1：不可改名、不可删除，只允许修改内容。"""
    if isinstance(row_or_id, BidderProfile):
        return row_or_id.id == DEFAULT_PROFILE_ID
    return row_or_id == DEFAULT_PROFILE_ID


def owner_display(session: Session, owner_id: UUID | None) -> str:
    if owner_id is None:
        return ""
    user = session.get(User, owner_id)
    if user is None:
        return ""
    return user.display_name or user.username


def can_edit_profile(actor: Actor | None, row: BidderProfile) -> bool:
    if actor is None:
        return False
    if actor.is_admin:
        return True
    return row.owner_id is not None and str(row.owner_id) == str(actor.id)


def visible_profiles_filter(session: Session, actor: Actor | None):
    """资料列表：管理员看全部；editor/viewer 也可见全部（editor 可复制，viewer 页面被隐藏）。"""
    _ = (session, actor)
    return None


def profile_for_tender(session: Session, tender_or_id: Tender | UUID | None) -> BidderProfile | None:
    """解析项目绑定的资料；历史项目未绑定时回退到第一份（升级前唯一资料 id=1）。"""
    tender: Tender | None = None
    if isinstance(tender_or_id, Tender):
        tender = tender_or_id
    elif tender_or_id is not None:
        tender = session.get(Tender, tender_or_id)
    if tender is not None:
        pid = getattr(tender, "bidder_profile_id", None)
        if pid is not None:
            row = session.get(BidderProfile, pid)
            if row is not None:
                return row
        owner_id = getattr(tender, "owner_id", None)
        if owner_id is not None and hasattr(session, "scalar"):
            owned = session.scalar(
                select(BidderProfile).where(BidderProfile.owner_id == owner_id).order_by(BidderProfile.id).limit(1)
            )
            if owned is not None:
                return owned
    if hasattr(session, "scalar"):
        return session.scalar(select(BidderProfile).order_by(BidderProfile.id).limit(1))
    return session.get(BidderProfile, 1)


def profiles_for_owner(session: Session, owner_id: UUID | None) -> list[BidderProfile]:
    if owner_id is None:
        return []
    return list(
        session.scalars(
            select(BidderProfile).where(BidderProfile.owner_id == owner_id).order_by(BidderProfile.id)
        )
    )


def resolve_profile_for_bind(session: Session, actor: Actor | None, profile_id: int | None) -> BidderProfile:
    """校验项目/写操作要绑定的资料：admin 可选全部，editor 只能选自己名下。"""
    if actor is None:
        raise PermissionError("未登录")
    if profile_id is not None:
        row = session.get(BidderProfile, profile_id)
        if row is None:
            raise LookupError("投标人资料不存在")
        if not actor.is_admin and (row.owner_id is None or str(row.owner_id) != str(actor.id)):
            raise PermissionError("只能选择自己名下的投标人资料；他人的资料请先复制一份")
        return row
    if actor.is_admin:
        row = session.scalar(select(BidderProfile).order_by(BidderProfile.id).limit(1))
        if row is None:
            raise LookupError("还没有投标人资料，请先新建一份")
        return row
    row = session.scalar(
        select(BidderProfile).where(BidderProfile.owner_id == actor.id).order_by(BidderProfile.id).limit(1)
    )
    if row is None:
        raise LookupError("你名下还没有投标人资料，请先新建或复制一份")
    return row


def _copy_stamps(stamps: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """复制印章文件为独立文件，删掉一方资料不会影响另一方。"""
    stamp_dir = get_settings().bidder_stamp_dir
    stamp_dir.mkdir(parents=True, exist_ok=True)
    copied: list[dict[str, Any]] = []
    for raw in stamps or []:
        item = copy.deepcopy(raw)
        old_name = Path(str(item.get("file") or "")).name
        if old_name and (stamp_dir / old_name).is_file():
            new_name = f"{Path(old_name).stem.split('-')[0]}-{uuid.uuid4().hex}{Path(old_name).suffix}"
            try:
                (stamp_dir / new_name).write_bytes((stamp_dir / old_name).read_bytes())
                item["file"] = new_name
            except OSError:
                pass
        item["id"] = uuid.uuid4().hex[:12]
        copied.append(item)
    return copied


def copy_profile(
    session: Session,
    source: BidderProfile,
    owner_id: UUID | None,
    name: str | None = None,
) -> BidderProfile:
    now_name = (name or "").strip() or f"{source.name or source.company_name or DEFAULT_NAME}（副本）"
    row = BidderProfile(
        name=now_name,
        owner_id=owner_id,
        extra=copy.deepcopy(source.extra or {}),
        stamps=_copy_stamps(source.stamps),
    )
    skip = {"id", "name", "owner_id", "extra", "stamps", "updated_at"}
    for col in BidderProfile.__table__.columns:
        if col.name not in skip:
            setattr(row, col.name, getattr(source, col.name))
    session.add(row)
    session.flush()
    return row


def delete_profile_files(row: BidderProfile) -> None:
    stamp_dir = get_settings().bidder_stamp_dir
    for stamp in row.stamps or []:
        name = Path(str(stamp.get("file") or "")).name
        if name:
            try:
                (stamp_dir / name).unlink(missing_ok=True)
            except OSError:
                pass
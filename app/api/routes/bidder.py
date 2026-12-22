"""投标人资料：可保留多份、归属个人；所有人可见，仅本人（或管理员）可改/删。"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas import (
    BidderProfileCreateIn,
    BidderProfileIn,
    BidderProfileOut,
    BidderProfileRenameIn,
    BidderProfileSummary,
    MaterialsIn,
    MaterialsOut,
    StampOut,
)
from app.config import get_settings
from app.core.db import get_session
from app.core.models import BidderProfile, Tender
from app.services import audit, auth as auth_service, bidder_profiles, pipeline, tech_params as tech_service

router = APIRouter(prefix="/bidder", tags=["bidder"])

STAMP_KINDS: dict[str, float] = {
    "company_seal": 2.4,
    "legal_rep_seal": 1.6,
    "authorized_sign": 1.4,
    "other": 2.0,
}
_MAX_STAMP_BYTES = 5 * 1024 * 1024


def _actor():
    actor = auth_service.current_actor()
    if actor is None:
        raise HTTPException(status_code=401, detail="未登录")
    return actor


def _can_edit(actor, row: BidderProfile) -> bool:
    return bidder_profiles.can_edit_profile(actor, row)


def _profile_out(session: Session, row: BidderProfile, actor) -> BidderProfileOut:
    out = BidderProfileOut.model_validate(row)
    is_default = bidder_profiles.is_default_profile(row)
    out.name = bidder_profiles.DEFAULT_NAME if is_default else (row.name or row.company_name or bidder_profiles.DEFAULT_NAME)
    out.is_default = is_default
    out.owner_id = row.owner_id
    out.owner_name = bidder_profiles.owner_display(session, row.owner_id)
    out.can_edit = _can_edit(actor, row)
    return out


def _get_or_404(session: Session, profile_id: int) -> BidderProfile:
    row = session.get(BidderProfile, profile_id)
    if row is None:
        raise HTTPException(status_code=404, detail="投标人资料不存在")
    return row


def _pick_default(session: Session, actor) -> BidderProfile | None:
    """默认资料：管理员优先固定选 id=1；其他人优先自己名下的第一份，其次全局第一份。"""
    if actor.is_admin and hasattr(session, "get"):
        builtin = session.get(BidderProfile, bidder_profiles.DEFAULT_PROFILE_ID)
        if builtin is not None:
            return builtin
    own = session.scalar(
        select(BidderProfile).where(BidderProfile.owner_id == actor.id).order_by(BidderProfile.id).limit(1)
    )
    if own is not None:
        return own
    return session.scalar(select(BidderProfile).order_by(BidderProfile.id).limit(1))


def _resolve(session: Session, profile_id: int | None, actor, *, write: bool = False) -> BidderProfile | None:
    if profile_id is None:
        row = _pick_default(session, actor)
        if row is None:
            return None
    else:
        row = _get_or_404(session, profile_id)
    if write and not _can_edit(actor, row):
        raise HTTPException(status_code=403, detail="只能修改自己名下的投标人资料；他人的资料请先复制一份")
    return row


@router.get("/profiles", response_model=list[BidderProfileSummary])
def list_profiles(session: Session = Depends(get_session)) -> list[BidderProfileSummary]:
    actor = _actor()
    rows = list(session.scalars(select(BidderProfile).order_by(BidderProfile.id)))
    bound_counts = dict(
        session.execute(
            select(Tender.bidder_profile_id, func.count()).where(Tender.bidder_profile_id.is_not(None)).group_by(Tender.bidder_profile_id)
        ).all()
    )
    items: list[BidderProfileSummary] = []
    for row in rows:
        is_default = bidder_profiles.is_default_profile(row)
        items.append(
            BidderProfileSummary(
                id=row.id,
                name=bidder_profiles.DEFAULT_NAME if is_default else (row.name or row.company_name or bidder_profiles.DEFAULT_NAME),
                is_default=is_default,
                company_name=row.company_name or "",
                owner_id=row.owner_id,
                owner_name=bidder_profiles.owner_display(session, row.owner_id),
                can_edit=_can_edit(actor, row),
                bound_projects=int(bound_counts.get(row.id, 0)),
                updated_at=row.updated_at,
            )
        )
    # 默认资料永远排第一；其余自己的排在前，其次按 id
    items.sort(key=lambda x: (0 if x.is_default else 1, not x.can_edit, x.id))
    return items


@router.post("/profiles", response_model=BidderProfileOut)
def create_profile(body: BidderProfileCreateIn, session: Session = Depends(get_session)) -> BidderProfileOut:
    actor = _actor()
    if body.copy_from is not None:
        source = _get_or_404(session, body.copy_from)
        row = bidder_profiles.copy_profile(session, source, actor.id, body.name or None)
        action = "bidder.profile.copy"
    else:
        name = (body.name or "").strip() or "新投标人资料"
        row = BidderProfile(name=name, company_name=(body.company_name or "").strip(), owner_id=actor.id)
        session.add(row)
        action = "bidder.profile.create"
    session.flush()
    audit.record(session, action, object_type="bidder_profile", object_id=str(row.id), detail={"name": row.name})
    session.commit()
    session.refresh(row)
    return _profile_out(session, row, actor)


@router.post("/profiles/{profile_id}/copy", response_model=BidderProfileOut)
def copy_profile(
    profile_id: int,
    body: BidderProfileCreateIn | None = None,
    session: Session = Depends(get_session),
) -> BidderProfileOut:
    actor = _actor()
    source = _get_or_404(session, profile_id)
    row = bidder_profiles.copy_profile(session, source, actor.id, (body.name if body else None) or None)
    session.flush()
    audit.record(session, "bidder.profile.copy", object_type="bidder_profile", object_id=str(row.id), detail={"source": profile_id})
    session.commit()
    session.refresh(row)
    return _profile_out(session, row, actor)


@router.patch("/profiles/{profile_id}", response_model=BidderProfileOut)
def rename_profile(
    profile_id: int,
    body: BidderProfileRenameIn,
    session: Session = Depends(get_session),
) -> BidderProfileOut:
    actor = _actor()
    row = _resolve(session, profile_id, actor, write=True)
    assert row is not None
    if bidder_profiles.is_default_profile(row):
        raise HTTPException(status_code=400, detail="默认投标人资料不能改名")
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="资料名称不能为空")
    row.name = name
    audit.record(session, "bidder.profile.rename", object_type="bidder_profile", object_id=str(row.id), detail={"name": name})
    session.commit()
    session.refresh(row)
    return _profile_out(session, row, actor)


@router.delete("/profiles/{profile_id}")
def delete_profile(profile_id: int, session: Session = Depends(get_session)) -> dict:
    actor = _actor()
    row = _resolve(session, profile_id, actor, write=True)
    assert row is not None
    if bidder_profiles.is_default_profile(row):
        raise HTTPException(status_code=400, detail="默认投标人资料不能删除")
    bound = int(session.scalar(select(func.count()).select_from(Tender).where(Tender.bidder_profile_id == row.id)) or 0)
    if bound > 0:
        raise HTTPException(status_code=409, detail=f"该资料已被 {bound} 个项目引用，请先把这些项目改绑到其它资料再删除")
    bidder_profiles.delete_profile_files(row)
    session.delete(row)
    audit.record(session, "bidder.profile.delete", object_type="bidder_profile", object_id=str(row.id), detail={"name": row.name})
    session.commit()
    return {"ok": True}


@router.get("", response_model=BidderProfileOut)
def get_profile(
    profile_id: int | None = None,
    session: Session = Depends(get_session),
) -> BidderProfileOut:
    actor = _actor()
    row = _resolve(session, profile_id, actor)
    if row is None:
        return BidderProfileOut()
    return _profile_out(session, row, actor)


@router.put("", response_model=BidderProfileOut)
def save_profile(
    body: BidderProfileIn,
    profile_id: int | None = None,
    session: Session = Depends(get_session),
) -> BidderProfileOut:
    actor = _actor()
    row = _resolve(session, profile_id, actor, write=True)
    if row is None:
        row = BidderProfile(id=bidder_profiles.DEFAULT_PROFILE_ID, name=bidder_profiles.DEFAULT_NAME, owner_id=actor.id)
        session.add(row)
    for key, value in body.model_dump().items():
        if key == "extra":
            extra = dict(value or {})
            if "product_specs" in extra:
                extra["product_specs"] = tech_service.normalize_product_specs(
                    extra.get("product_specs")
                )
            value = extra
        setattr(row, key, value)
    if bidder_profiles.is_default_profile(row):
        row.name = bidder_profiles.DEFAULT_NAME
    elif not (row.name or "").strip():
        row.name = row.company_name or bidder_profiles.DEFAULT_NAME
    session.flush()
    audit.record(
        session,
        "bidder.profile.save",
        object_type="bidder_profile",
        object_id=str(row.id),
        detail={"fields": len(body.model_dump())},
    )
    session.commit()
    session.refresh(row)
    return _profile_out(session, row, actor)


@router.get("/materials", response_model=MaterialsOut)
def get_materials(
    profile_id: int | None = None,
    session: Session = Depends(get_session),
) -> MaterialsOut:
    actor = _actor()
    row = _resolve(session, profile_id, actor)
    extra = (row.extra or {}) if row is not None else {}
    perf = extra.get("performances")
    people = extra.get("personnel")
    perf = perf if isinstance(perf, list) else []
    people = people if isinstance(people, list) else []
    return MaterialsOut(
        performances=perf,
        personnel=people,
        stats={"performances": len(perf), "personnel": len(people)},
    )


@router.put("/materials", response_model=MaterialsOut)
def save_materials(
    body: MaterialsIn,
    profile_id: int | None = None,
    session: Session = Depends(get_session),
) -> MaterialsOut:
    actor = _actor()
    row = _resolve(session, profile_id, actor, write=True)
    if row is None:
        row = BidderProfile(id=1, name="默认投标人资料", owner_id=actor.id)
        session.add(row)
        session.flush()
    # set_materials 使用独立事务按 profile_id 写入，先提交确保新资料对它可见
    session.commit()
    try:
        result = pipeline.set_materials(
            [x.model_dump() for x in body.performances],
            [x.model_dump() for x in body.personnel],
            profile_id=row.id,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    audit.record(
        session,
        "bidder.materials.save",
        object_type="bidder_profile",
        object_id=str(row.id),
        detail={"performances": len(body.performances), "personnel": len(body.personnel)},
    )
    session.commit()
    return MaterialsOut(**result)


def _stamp_ext(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    raise HTTPException(status_code=400, detail="仅支持 PNG 或 JPG 图片")


@router.post("/stamps", response_model=list[StampOut])
async def upload_stamp(
    file: UploadFile = File(...),
    kind: str = Form("company_seal"),
    name: str = Form(""),
    height_cm: float | None = Form(None),
    profile_id: int | None = None,
    session: Session = Depends(get_session),
) -> list[StampOut]:
    """上传盖章/签字模板；同一种 kind 只保留一张，新图覆盖旧图。"""
    actor = _actor()
    if kind not in STAMP_KINDS:
        raise HTTPException(status_code=400, detail="未知的模板类型")
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="图片内容为空")
    if len(data) > _MAX_STAMP_BYTES:
        raise HTTPException(status_code=400, detail="图片不能超过 5MB")
    ext = _stamp_ext(data)
    row = _resolve(session, profile_id, actor, write=True)
    if row is None:
        row = BidderProfile(id=1, name="默认投标人资料", owner_id=actor.id)
        session.add(row)
        session.flush()
    stamp_dir = get_settings().bidder_stamp_dir
    stamp_dir.mkdir(parents=True, exist_ok=True)
    file_name = f"{kind}-{uuid.uuid4().hex}{ext}"
    (stamp_dir / file_name).write_bytes(data)

    stamps = [dict(s) for s in (row.stamps or [])]
    replaced = [s for s in stamps if s.get("kind") == kind]
    for old in replaced:
        old_file = Path(str(old.get("file") or ""))
        if old_file.name:
            try:
                (stamp_dir / old_file.name).unlink(missing_ok=True)
            except OSError:
                pass
    stamps = [s for s in stamps if s.get("kind") != kind]
    entry = {
        "id": uuid.uuid4().hex[:12],
        "name": (name or "").strip() or {"company_seal": "企业公章", "legal_rep_seal": "法定代表人章", "authorized_sign": "授权代表签字", "other": "其他印章"}[kind],
        "kind": kind,
        "file": file_name,
        "height_cm": float(height_cm or STAMP_KINDS[kind]),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    stamps.append(entry)
    row.stamps = stamps
    audit.record(session, "bidder.stamp.upload", object_type="bidder_profile", object_id=str(row.id), detail={"kind": kind, "id": entry["id"]})
    session.commit()
    return [StampOut(**s) for s in row.stamps]


@router.delete("/stamps/{stamp_id}", response_model=list[StampOut])
def delete_stamp(
    stamp_id: str,
    profile_id: int | None = None,
    session: Session = Depends(get_session),
) -> list[StampOut]:
    actor = _actor()
    row = _resolve(session, profile_id, actor, write=True)
    if row is None:
        return []
    stamps = [dict(s) for s in (row.stamps or [])]
    target = next((s for s in stamps if s.get("id") == stamp_id), None)
    if target is None:
        raise HTTPException(status_code=404, detail="模板不存在")
    rest = [s for s in stamps if s.get("id") != stamp_id]
    old_file = Path(str(target.get("file") or ""))
    if old_file.name:
        try:
            (get_settings().bidder_stamp_dir / old_file.name).unlink(missing_ok=True)
        except OSError:
            pass
    row.stamps = rest
    audit.record(session, "bidder.stamp.delete", object_type="bidder_profile", object_id=str(row.id), detail={"id": stamp_id})
    session.commit()
    return [StampOut(**s) for s in row.stamps]


@router.get("/stamps/{stamp_id}/image")
def get_stamp_image(
    stamp_id: str,
    profile_id: int | None = None,
    session: Session = Depends(get_session),
) -> FileResponse:
    actor = _actor()
    row = _resolve(session, profile_id, actor)
    target = next((s for s in ((row.stamps or []) if row else []) if s.get("id") == stamp_id), None)
    if target is None:
        raise HTTPException(status_code=404, detail="模板不存在")
    file_path = get_settings().bidder_stamp_dir / Path(str(target.get("file") or "")).name
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail="模板文件已丢失")
    media = "image/png" if file_path.suffix.lower() == ".png" else "image/jpeg"
    return FileResponse(file_path, media_type=media)
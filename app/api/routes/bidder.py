"""投标人资料：全局一份，供待填清单给建议值。"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.schemas import (
    BidderProfileIn,
    BidderProfileOut,
    MaterialsIn,
    MaterialsOut,
    StampOut,
)
from app.config import get_settings
from app.core.db import get_session
from app.core.models import BidderProfile
from app.services import audit, pipeline

router = APIRouter(prefix="/bidder", tags=["bidder"])

STAMP_KINDS: dict[str, float] = {
    "company_seal": 2.4,
    "legal_rep_seal": 1.6,
    "authorized_sign": 1.4,
    "other": 2.0,
}
_MAX_STAMP_BYTES = 5 * 1024 * 1024


@router.get("", response_model=BidderProfileOut)
def get_profile(session: Session = Depends(get_session)) -> BidderProfileOut:
    row = session.get(BidderProfile, 1)
    if row is None:
        return BidderProfileOut()
    return BidderProfileOut.model_validate(row)


@router.put("", response_model=BidderProfileOut)
def save_profile(
    body: BidderProfileIn, session: Session = Depends(get_session)
) -> BidderProfileOut:
    row = session.get(BidderProfile, 1)
    if row is None:
        row = BidderProfile(id=1)
        session.add(row)
    for key, value in body.model_dump().items():
        setattr(row, key, value)
    audit.record(session, "bidder.profile.save", object_type="bidder_profile", object_id="1", detail={"fields": len(body.model_dump())})
    session.commit()
    session.refresh(row)
    return BidderProfileOut.model_validate(row)


@router.get("/materials", response_model=MaterialsOut)
def get_materials(session: Session = Depends(get_session)) -> MaterialsOut:
    row = session.get(BidderProfile, 1)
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
def save_materials(body: MaterialsIn, session: Session = Depends(get_session)) -> MaterialsOut:
    try:
        result = pipeline.set_materials(
            [x.model_dump() for x in body.performances],
            [x.model_dump() for x in body.personnel],
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    audit.log_action(
        "bidder.materials.save",
        object_type="bidder_profile",
        object_id="1",
        detail={"performances": len(body.performances), "personnel": len(body.personnel)},
    )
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
    session: Session = Depends(get_session),
) -> list[StampOut]:
    """上传盖章/签字模板；同一种 kind 只保留一张，新图覆盖旧图。"""
    if kind not in STAMP_KINDS:
        raise HTTPException(status_code=400, detail="未知的模板类型")
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="图片内容为空")
    if len(data) > _MAX_STAMP_BYTES:
        raise HTTPException(status_code=400, detail="图片不能超过 5MB")
    ext = _stamp_ext(data)
    stamp_dir = get_settings().bidder_stamp_dir
    stamp_dir.mkdir(parents=True, exist_ok=True)
    file_name = f"{kind}-{uuid.uuid4().hex}{ext}"
    (stamp_dir / file_name).write_bytes(data)

    row = session.get(BidderProfile, 1)
    if row is None:
        row = BidderProfile(id=1)
        session.add(row)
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
    audit.record(session, "bidder.stamp.upload", object_type="bidder_profile", object_id="1", detail={"kind": kind, "id": entry["id"]})
    session.commit()
    return [StampOut(**s) for s in row.stamps]


@router.delete("/stamps/{stamp_id}", response_model=list[StampOut])
def delete_stamp(stamp_id: str, session: Session = Depends(get_session)) -> list[StampOut]:
    row = session.get(BidderProfile, 1)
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
    audit.record(session, "bidder.stamp.delete", object_type="bidder_profile", object_id="1", detail={"id": stamp_id})
    session.commit()
    return [StampOut(**s) for s in row.stamps]


@router.get("/stamps/{stamp_id}/image")
def get_stamp_image(stamp_id: str, session: Session = Depends(get_session)) -> FileResponse:
    row = session.get(BidderProfile, 1)
    target = next((s for s in ((row.stamps or []) if row else []) if s.get("id") == stamp_id), None)
    if target is None:
        raise HTTPException(status_code=404, detail="模板不存在")
    file_path = get_settings().bidder_stamp_dir / Path(str(target.get("file") or "")).name
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail="模板文件已丢失")
    media = "image/png" if file_path.suffix.lower() == ".png" else "image/jpeg"
    return FileResponse(file_path, media_type=media)

"""投标人资料：全局一份，供待填清单给建议值。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.schemas import BidderProfileIn, BidderProfileOut, MaterialsIn, MaterialsOut
from app.core.db import get_session
from app.core.models import BidderProfile
from app.services import audit, pipeline

router = APIRouter(prefix="/bidder", tags=["bidder"])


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

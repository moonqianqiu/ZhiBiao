"""OCR 能力探测：前端据此决定显不显示“OCR 识别”按钮与出境提示。"""

from __future__ import annotations

from fastapi import APIRouter

from app.config import get_settings
from app.services import ocr

router = APIRouter(prefix="/ocr", tags=["ocr"])


@router.get("/capabilities")
def ocr_capabilities() -> dict[str, bool | str | int]:
    cfg = get_settings()
    ok, reason = ocr.available(cfg)
    return {
        "available": ok,
        "reason": reason,
        "egress_host": ocr.egress_host(cfg),
        "max_pages": cfg.ocr_max_pages,
        "model": cfg.ocr_model if ok else "",
    }
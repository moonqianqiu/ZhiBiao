"""模型调用计量：把每次 LLM 请求的 token、耗时、错误写进 runs 表。"""

from __future__ import annotations

from datetime import datetime, time, timedelta
import threading
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import case, delete, func, literal_column, select
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.core.models import Run, Tender, User

LOCAL_TZ = ZoneInfo("Asia/Shanghai")


class UsageRecorder:
    """可调用对象，直接传给 LLMClient(on_usage=...)。"""

    def __init__(self, tender_id: UUID) -> None:
        self.tender_id = tender_id
        self.calls = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.ms = 0
        self._lock = threading.Lock()

    def __call__(
        self,
        stage: str,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        ms: int,
        error: str | None,
    ) -> None:
        with self._lock:
            self.calls += 1
            self.prompt_tokens += prompt_tokens
            self.completion_tokens += completion_tokens
            self.ms += ms
        with SessionLocal() as session, session.begin():
            session.add(
                Run(
                    tender_id=self.tender_id,
                    stage=stage,
                    model=model,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    ms=ms,
                    error=error[:500] if error else None,
                )
            )


def clear_runs(session: Session, tender_id: UUID | None = None) -> int:
    """清理模型调用用量记录（可按项目过滤），返回删除条数；调用方负责提交。"""
    stmt = delete(Run)
    if tender_id is not None:
        stmt = stmt.where(Run.tender_id == tender_id)
    result = session.execute(stmt)
    return int(result.rowcount or 0)


def summary(session: Session, tender_id: UUID) -> dict[str, int]:
    row = session.execute(
        select(
            func.count(Run.id),
            func.coalesce(func.sum(Run.prompt_tokens), 0),
            func.coalesce(func.sum(Run.completion_tokens), 0),
            func.coalesce(func.sum(Run.ms), 0),
        ).where(Run.tender_id == tender_id)
    ).one()
    return {
        "calls": int(row[0]),
        "prompt_tokens": int(row[1]),
        "completion_tokens": int(row[2]),
        "ms": int(row[3]),
    }


def _day_expr():
    return literal_column("(runs.created_at AT TIME ZONE 'Asia/Shanghai')::date")


def _row_dict(row) -> dict[str, int | str | None]:
    prompt = int(row.prompt_tokens or 0)
    completion = int(row.completion_tokens or 0)
    return {
        "calls": int(row.calls or 0),
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "tokens": prompt + completion,
        "ms": int(row.ms or 0),
        "errors": int(row.errors or 0),
    }


def dashboard(session: Session, days: int = 30) -> dict:
    """全局用量看板：最近 N 天总量、按天、按模型/阶段/项目。"""
    days = max(1, min(int(days), 180))
    end_day = datetime.now(LOCAL_TZ).date()
    start_day = end_day - timedelta(days=days - 1)
    start_at = datetime.combine(start_day, time.min, tzinfo=LOCAL_TZ)

    base = select(
        func.count(Run.id).label("calls"),
        func.coalesce(func.sum(Run.prompt_tokens), 0).label("prompt_tokens"),
        func.coalesce(func.sum(Run.completion_tokens), 0).label("completion_tokens"),
        func.coalesce(func.sum(Run.ms), 0).label("ms"),
        func.coalesce(func.sum(case((Run.error.is_not(None), 1), else_=0)), 0).label("errors"),
    ).where(Run.created_at >= start_at)

    totals = _row_dict(session.execute(base).one())

    daily_rows = session.execute(
        base.add_columns(_day_expr().label("day"))
        .group_by(literal_column("day"))
        .order_by(literal_column("day"))
    ).all()
    by_day = {str(r.day): _row_dict(r) for r in daily_rows}
    daily = []
    for i in range(days):
        day = start_day + timedelta(days=i)
        key = day.isoformat()
        daily.append({"date": key, **(by_day.get(key) or _zero())})

    def grouped(column, label_key: str) -> list[dict]:
        rows = session.execute(
            base.add_columns(column.label("bucket")).group_by(column)
        ).all()
        out = []
        for r in rows:
            bucket = getattr(r, "bucket")
            out.append({label_key: bucket or "未记录", **_row_dict(r)})
        out.sort(key=lambda x: (x["tokens"], x["calls"]), reverse=True)
        return out

    by_model = grouped(Run.model, "model")
    by_stage = grouped(Run.stage, "stage")

    rows = session.execute(
        select(
            Run.tender_id,
            Tender.filename,
            func.count(Run.id).label("calls"),
            func.coalesce(func.sum(Run.prompt_tokens), 0).label("prompt_tokens"),
            func.coalesce(func.sum(Run.completion_tokens), 0).label("completion_tokens"),
            func.coalesce(func.sum(Run.ms), 0).label("ms"),
            func.coalesce(func.sum(case((Run.error.is_not(None), 1), else_=0)), 0).label("errors"),
        )
        .outerjoin(Tender, Tender.id == Run.tender_id)
        .where(Run.created_at >= start_at)
        .group_by(Run.tender_id, Tender.filename)
        .order_by(
            (func.coalesce(func.sum(Run.prompt_tokens), 0) + func.coalesce(func.sum(Run.completion_tokens), 0)).desc()
        )
        .limit(20)
    ).all()
    by_tender = [
        {
            "tender_id": r.tender_id,
            "filename": r.filename or "已删除项目",
            **_row_dict(r),
        }
        for r in rows
    ]

    user_rows = session.execute(
        select(
            Tender.owner_id,
            User.username,
            User.display_name,
            func.count(Run.id).label("calls"),
            func.coalesce(func.sum(Run.prompt_tokens), 0).label("prompt_tokens"),
            func.coalesce(func.sum(Run.completion_tokens), 0).label("completion_tokens"),
            func.coalesce(func.sum(Run.ms), 0).label("ms"),
            func.coalesce(func.sum(case((Run.error.is_not(None), 1), else_=0)), 0).label("errors"),
        )
        .outerjoin(Tender, Tender.id == Run.tender_id)
        .outerjoin(User, User.id == Tender.owner_id)
        .where(Run.created_at >= start_at)
        .group_by(Tender.owner_id, User.username, User.display_name)
    ).all()
    by_user = []
    for r in user_rows:
        label = r.display_name or r.username or "未归属"
        by_user.append(
            {
                "user_id": r.owner_id,
                "username": r.username or "",
                "display_name": label,
                **_row_dict(r),
            }
        )
    by_user.sort(key=lambda x: (x["tokens"], x["calls"]), reverse=True)

    return {
        "days": days,
        "totals": totals,
        "daily": daily,
        "by_model": by_model,
        "by_stage": by_stage,
        "by_tender": by_tender,
        "by_user": by_user,
    }


def _zero() -> dict[str, int]:
    return {
        "calls": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "tokens": 0,
        "ms": 0,
        "errors": 0,
    }

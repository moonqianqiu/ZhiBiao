"""模型调用计量：把每次 LLM 请求的 token、耗时、错误写进 runs 表。"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.core.models import Run


class UsageRecorder:
    """可调用对象，直接传给 LLMClient(on_usage=...)。"""

    def __init__(self, tender_id: UUID) -> None:
        self.tender_id = tender_id
        self.calls = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.ms = 0

    def __call__(
        self,
        stage: str,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        ms: int,
        error: str | None,
    ) -> None:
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

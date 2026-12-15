"""读标自检的库侧装配：用真实 PG 插两页文本，确认能从库里读出来并报矛盾。"""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.core.db import SessionLocal
from app.core.models import Page, Tender
from app.services import selfcheck


@pytest.fixture()
def tender_with_pages():
    try:
        with SessionLocal() as session, session.begin():
            tender = Tender(filename=f"test_selfcheck_{uuid4().hex}.pdf", status="extracted", meta={})
            session.add(tender)
            session.flush()
            tid = tender.id
            session.add_all(
                [
                    Page(tender_id=tid, page_no=1, text="最高投标限价：300 万元。"),
                    Page(tender_id=tid, page_no=9, text="最高投标限价：320 万元，超过作废标处理。"),
                ]
            )
    except Exception as exc:  # noqa: BLE001 - 没起 PG 时跳过
        pytest.skip(f"PostgreSQL 不可用：{exc}")

    yield tid

    with SessionLocal() as session, session.begin():
        session.query(Page).filter(Page.tender_id == tid).delete()
        session.query(Tender).filter(Tender.id == tid).delete()


def test_build_reports_price_cap_conflict(tender_with_pages) -> None:
    with SessionLocal() as session:
        result = selfcheck.build(session, tender_with_pages)

    assert result.checked_pages == 2
    assert result.hits["price_cap"] == 2
    finding = next(f for f in result.findings if f.key == "price_cap")
    assert [i.page for i in finding.items] == [1, 9]
    assert {i.value for i in finding.items} == {"300万元", "320万元"}
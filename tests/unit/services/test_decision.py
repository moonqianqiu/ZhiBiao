"""一页纸决策单：截止时间解析与倒计时测试。"""

from __future__ import annotations

from datetime import datetime

from app.services.decision import TZ, countdown, parse_deadline


def test_parse_deadline_chinese_and_iso_formats() -> None:
    assert parse_deadline("2026年12月25日 09:30") == datetime(2026, 12, 25, 9, 30, tzinfo=TZ)
    assert parse_deadline("2026-12-25 14:05（北京时间）") == datetime(2026, 12, 25, 14, 5, tzinfo=TZ)
    assert parse_deadline("2026年12月25日下午3点30分") == datetime(2026, 12, 25, 15, 30, tzinfo=TZ)
    assert parse_deadline("2026/12/25") == datetime(2026, 12, 25, 0, 0, tzinfo=TZ)
    assert parse_deadline("另行通知") is None
    assert parse_deadline("2026-02-30 10:00") is None


def test_countdown_uses_asia_shanghai_and_handles_expired() -> None:
    now = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)
    result = countdown("2026年12月25日 09:30", now)
    assert result["parsed"] is True
    assert result["expired"] is False
    assert result["days"] == 6
    assert result["hours"] == 21
    assert result["minutes"] == 30
    assert result["urgent"] is False

    expired = countdown("2026年12月17日 09:30", now)
    assert expired["expired"] is True
    assert expired["days"] == 0
    assert "已超过" in expired["note"]

    unknown = countdown("2026年12月25日 上午", now)
    assert unknown["parsed"] is True
    assert unknown["total_hours"] == 156.0


def test_countdown_preserves_unparsed_text() -> None:
    result = countdown("见补遗书", datetime(2026, 12, 18, 12, 0, tzinfo=TZ))
    assert result["parsed"] is False
    assert result["deadline"] == "见补遗书"
    assert "人工确认" in result["note"]

    missing = countdown("")
    assert missing["parsed"] is False
    assert "没有" in missing["note"]
"""一页纸决策单：截止时间解析与倒计时测试。"""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

from app.services.decision import TZ, _review_risks, _sort_risks, countdown, parse_deadline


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


def test_review_findings_merge_into_decision_risks() -> None:
    sections = [SimpleNamespace(seq=12, id=101, title="服务实施方案")]
    meta = {
        "ai_review": {
            "stale": False,
            "findings": [
                {
                    "severity": "high",
                    "category": "响应深度",
                    "section_seq": 12,
                    "quote": "我们将提供优质服务。",
                    "issue": "缺少具体服务响应时限。",
                    "suggestion": "补充 7×24 小时响应与到场时限。",
                },
                {
                    "severity": "low",
                    "category": "空泛套话",
                    "section_seq": 99,
                    "quote": "",
                    "issue": "措辞较空泛。",
                    "suggestion": "补充量化指标。",
                },
            ],
        }
    }
    risks = _review_risks(meta, sections)
    assert len(risks) == 2
    first = risks[0]
    assert first["source"] == "review"
    assert first["level"] == "high"
    assert first["section_id"] == 101
    assert "第 12 章《服务实施方案》" in first["title"]
    assert "缺少具体服务响应时限" in first["detail"]
    assert first["hint"] == "补充 7×24 小时响应与到场时限。"
    assert risks[1]["section_id"] is None

    sorted_risks = _sort_risks(risks + [{"level": "high", "source": "check", "title": "R01 规则"}])
    assert [r["source"] for r in sorted_risks] == ["check", "review", "review"]


def test_stale_review_risk_is_marked() -> None:
    meta = {
        "ai_review": {
            "stale": True,
            "findings": [
                {
                    "severity": "medium",
                    "category": "前后一致",
                    "section_seq": 1,
                    "issue": "前后表述不一致。",
                }
            ],
        }
    }
    risks = _review_risks(meta, [])
    assert len(risks) == 1
    assert "已过期" in risks[0]["title"]
    assert _review_risks({}, []) == []
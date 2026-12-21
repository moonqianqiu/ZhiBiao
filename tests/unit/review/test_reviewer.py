from __future__ import annotations

import shutil
from uuid import uuid4

import pytest

from app.config import PROJECT_ROOT, get_settings
from app.core.db import SessionLocal
from app.core.models import Section, Tender
from app.review import reviewer


def test_make_batches_splits_and_truncates() -> None:
    blocks = [(1, "一" * 60), (2, "二" * 60), (3, "三" * 900)]
    batches = reviewer.make_batches(blocks, max_chars=100)
    assert len(batches) == 3
    assert batches[0][0][0] == 1
    assert batches[1][0][0] == 2
    assert "本章过长，已截断" in batches[2][0][1]


def test_normalize_findings_cleans_and_locates_section() -> None:
    sections = {1: "本项目将建立完善的服务保障体系。", 2: "人员配置方面安排专职项目经理。"}
    raw = {
        "findings": [
            {
                "severity": "高",
                "category": "响应深度",
                "section_seq": 1,
                "quote": "本项目将建立完善的服务保障体系。",
                "issue": "只喊口号，没有具体流程",
                "suggestion": "补充巡检频次与应急响应时限",
            },
            {
                "severity": "medium",
                "category": "未知分类",
                "section_seq": 99,
                "quote": "安排专职项目经理",
                "issue": "未说明经验要求",
                "suggestion": "补充从业年限",
            },
            {
                "severity": "low",
                "category": "逻辑结构",
                "section_seq": 999,
                "quote": "原文里没有的句子",
                "issue": "无法定位应丢弃",
                "suggestion": "x",
            },
            {
                "severity": "high",
                "category": "响应深度",
                "section_seq": 1,
                "quote": "本项目将建立完善的服务保障体系。",
                "issue": "只喊口号，没有具体流程",
                "suggestion": "重复条目",
            },
        ]
    }
    out = reviewer.normalize_findings(raw, sections, max_findings=10)
    assert len(out) == 2
    assert out[0]["severity"] == "high"
    assert out[1]["section_seq"] == 2
    assert out[1]["category"] == "其他"
    assert out[1]["suggestion"] == "补充从业年限"
    stale = reviewer.normalize_findings(
        {
            "findings": [
                {
                    "severity": "high",
                    "category": "台账一致性",
                    "section_seq": 1,
                    "quote": "正文里早已删掉的旧句子100%足额配发",
                    "issue": "引用旧稿",
                    "suggestion": "不应保留",
                }
            ]
        },
        sections,
        max_findings=5,
    )
    assert stale == []


def test_normalize_findings_handles_bad_shape() -> None:
    assert reviewer.normalize_findings({"findings": "oops"}, {1: "x"}, max_findings=3) == []
    assert reviewer.normalize_findings([], {1: "x"}, max_findings=3) == []


class FakeReviewLLM:
    instances: list["FakeReviewLLM"] = []

    def __init__(self, cfg, on_usage=None) -> None:
        self.cfg = cfg
        self.stage = ""
        self.available = True
        self.calls: list[tuple[str, str]] = []
        FakeReviewLLM.instances.append(self)

    def call_json(self, system: str, user: str, **_kwargs) -> dict:
        self.calls.append((system, user))
        return {
            "findings": [
                {
                    "severity": "high",
                    "category": "响应深度",
                    "section_seq": 1,
                    "quote": "建立完善的服务保障体系",
                    "issue": "缺少具体响应时限",
                    "suggestion": "补充 30 分钟响应、4 小时到场等指标",
                }
            ]
        }


@pytest.fixture()
def review_tender(monkeypatch):
    tender_id = None
    try:
        with SessionLocal() as session, session.begin():
            tender = Tender(filename=f"test_review_{uuid4().hex}.pdf", status="ready", meta={})
            session.add(tender)
            session.flush()
            session.add(
                Section(
                    tender_id=tender.id,
                    seq=1,
                    title="服务方案",
                    strategy="llm",
                    target_words=300,
                    body="本项目将建立完善的服务保障体系，确保服务质量。",
                    blocks=[{"type": "text", "text": "本项目将建立完善的服务保障体系，确保服务质量。"}],
                    word_count=23,
                    version=1,
                )
            )
            tender_id = tender.id
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"PostgreSQL 不可用：{exc}")

    extract = {
        "facts": [{"fact_key": "project_name", "value": "测试服务项目", "state": "ok"}],
        "scores": [{"seq": 1, "kind": "score", "factor": "服务方案", "standard": "响应及时", "max_score": 20}],
    }
    outline = {"sections": [{"seq": 1, "title": "服务方案", "score_item_ids": [1]}]}

    def fake_read(_tender_id, name):
        if name == "extract":
            return extract
        if name == "outline":
            return outline
        return None

    monkeypatch.setattr(reviewer, "_read_artifact", fake_read)
    monkeypatch.setattr(reviewer, "LLMClient", FakeReviewLLM)
    FakeReviewLLM.instances = []
    yield tender_id

    art = PROJECT_ROOT / "data" / "artifacts" / str(tender_id)
    if art.exists():
        shutil.rmtree(art)
    with SessionLocal() as session, session.begin():
        session.query(Section).filter(Section.tender_id == tender_id).delete()
        session.query(Tender).filter(Tender.id == tender_id).delete()


def test_run_review_uses_independent_context_and_persists(review_tender) -> None:
    tender_id = review_tender
    seen_progress: list[int] = []
    result = reviewer.run_review(tender_id, get_settings(), lambda pct, _msg: seen_progress.append(pct))

    assert result["stale"] is False
    assert result["stats"]["total"] == 1
    assert result["stats"]["high"] == 1
    assert result["findings"][0]["section_seq"] == 1
    assert seen_progress

    llm = FakeReviewLLM.instances[-1]
    assert llm.stage == "review"
    assert "独立" in llm.calls[0][0]
    user = llm.calls[0][1]
    assert "测试服务项目" in user and "服务方案" in user and "本项目将建立完善" in user

    with SessionLocal() as session:
        tender = session.get(Tender, tender_id)
        meta = tender.meta
    assert meta["ai_review"]["findings"][0]["category"] == "响应深度"
    assert (PROJECT_ROOT / "data" / "artifacts" / str(tender_id) / "review.json").exists()

def test_normalize_findings_drops_positive_confirmations() -> None:
    raw = {
        "findings": [
            {
                "severity": "high",
                "category": "台账一致性",
                "section_seq": 13,
                "quote": "项目经理张建国持有信息系统项目管理师证书",
                "issue": "正文称张建国持信息系统项目管理师证书，与资料一致，无问题。",
                "suggestion": "无需修改",
            },
            {
                "severity": "high",
                "category": "台账一致性",
                "section_seq": 13,
                "quote": "项目经理张建国持有信息系统项目管理师证书",
                "issue": "正文称张建国持信息系统项目管理师证书，但资料中张建国为水利水电工程二级建造师，证书与资料不一致。",
                "suggestion": "按资料实际证书改写",
            },
        ]
    }
    out = reviewer.normalize_findings(
        raw, {13: "项目经理张建国持有信息系统项目管理师证书。"}, max_findings=10
    )
    assert len(out) == 1
    assert "不一致" in out[0]["issue"]

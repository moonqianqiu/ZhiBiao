"""投标人资料补充清单单测。"""

from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from app.core.models import BidderProfile, Tender
from app.services import bidder_checklist


def _bidder(**kw):
    base = dict(
        company_name="示例公司",
        credit_code="91110000000000000X",
        legal_rep="张三",
        address="北京市",
        authorized_rep="李四",
        phone="010-12345678",
        email="a@example.com",
        bank_name="某银行",
        bank_account="6222000011112222",
        contact_person="王五",
        office_address="北京市海淀区",
        qualification="",
        qualification_no="",
        qualification_expiry="",
        safety_cert_no="",
        safety_cert_expiry="",
        iso_cert="",
        credit_rating="",
        no_major_violation="",
        business_scope="环境技术咨询与检测服务、会务及职工活动策划与执行、环保设备销售与运维",
        small_enterprise_type="",
        employees="",
        annual_revenue="",
        total_assets="",
        product_name="",
        manufacturer="",
        warranty_period="",
        supply_cycle="",
        local_service_address="",
        performance_placeholder="",
        extra={
            "performances": [
                {"name": "某单位职工体检服务", "proof": "验收证明", "amount": "50 万元"},
            ],
            "personnel": [{"name": "张建国", "role": "项目经理", "cert_no": "123"}],
        },
        stamps=[],
    )
    base.update(kw)
    return SimpleNamespace(**base)


def test_clothing_tender_flags_scope_and_performance_risk():
    bidder = _bidder()
    tender = SimpleNamespace(id=uuid4(), filename="某公安局2026年服装采购.pdf", meta={"quote": {"total": "1000000"}})
    session = SimpleNamespace(get=lambda model, _id: bidder if model is BidderProfile else tender)
    extract = {"facts": [{"value": "投标文件须签字并盖章", "label": "签章要求", "fact_key": "sign_require"}]}
    with patch.object(bidder_checklist.pipeline, "read_artifact", return_value=extract):
        out = bidder_checklist.build_checklist(session, tender.id)
    keys = {i["key"] for i in out["blocking"]}
    assert "business_scope.subject" in keys
    assert "performance.subject" in keys
    assert out["ready"] is False
    assert out["subject"] == "服装"
    # 报价已填，不产生报价缺口；签章模板缺失属于必须补
    assert "quote" not in keys
    assert "stamps" in keys
    assert bidder_checklist.needs_ack(out, {}) is True
    assert bidder_checklist.needs_ack(out, {"bidder_checklist_ack": True}) is False


def test_matching_performance_clears_subject_risk():
    bidder = _bidder(
        business_scope="服装制造、制服生产与销售",
        extra={
            "performances": [
                {"name": "某单位2025年服装采购项目", "proof": "合同关键页", "subject": "制服"},
            ],
            "personnel": [{"name": "张建国", "role": "项目经理", "cert_no": "123"}],
        },
    )
    tender = SimpleNamespace(id=uuid4(), filename="某公安局2026年服装采购.pdf", meta={"quote": {"total": "100"}})
    session = SimpleNamespace(get=lambda model, _id: bidder if model is BidderProfile else tender)
    with patch.object(bidder_checklist.pipeline, "read_artifact", return_value={}):
        out = bidder_checklist.build_checklist(session, tender.id)
    keys = {i["key"] for i in out["items"] if i["status"] == "risk"}
    assert "business_scope.subject" not in keys
    assert "performance.subject" not in keys


def test_ready_checklist_does_not_need_ack():
    assert bidder_checklist.needs_ack({"ready": True}, {}) is False


def test_full_auto_auto_acks_only_in_full_mode():
    checklist = {"ready": False, "blocking": [{"label": "类似业绩"}]}
    assert bidder_checklist.auto_ack_in_full_auto(checklist, {}, "full") is True
    assert bidder_checklist.auto_ack_in_full_auto(checklist, {"bidder_checklist_ack": True}, "full") is False
    assert bidder_checklist.auto_ack_in_full_auto(checklist, {}, "assist") is False
    assert bidder_checklist.auto_ack_in_full_auto(checklist, {}, "full", enabled=False) is False


def test_required_qualification_mismatch_is_flagged():
    bidder = _bidder(qualification="环保工程专业承包三级")
    tender = SimpleNamespace(id=uuid4(), filename="供水工程施工.pdf", meta={"quote": {"total": "100"}})
    session = SimpleNamespace(get=lambda model, _id: bidder if model is BidderProfile else tender)
    extract = {
        "facts": [
            {
                "fact_key": "qualification_summary",
                "value": "具备水利水电工程施工总承包三级及以上资质；具有有效的安全生产许可证",
                "label": "资格要求",
            }
        ]
    }
    with patch.object(bidder_checklist.pipeline, "read_artifact", return_value=extract):
        out = bidder_checklist.build_checklist(session, tender.id)
    keys = {i["key"] for i in out["blocking"]}
    assert "qualification.match" in keys
    assert out["ready"] is False


def test_context_bidder_block_exposes_extended_material_fields():
    from app.agent import context

    bidder = _bidder(
        extra={
            "performances": [
                {
                    "name": "某供水项目",
                    "proof": "验收证明",
                    "amount": "100 万元",
                    "completed_at": "2025-01-01",
                    "purchaser": "某采购人",
                    "contract_no": "HT-001",
                    "subject": "供水施工",
                    "is_similar": "是",
                }
            ],
            "personnel": [
                {
                    "name": "张建国",
                    "role": "项目经理",
                    "cert_no": "CERT-1",
                    "cert_expiry": "2028-01-01",
                    "cert_name": "二级建造师",
                    "major": "水利水电工程",
                    "title": "高级工程师",
                    "work_years": "15",
                }
            ],
        }
    )
    text = context.bidder_block(bidder)
    assert "采购人：某采购人" in text and "合同编号：HT-001" in text
    assert "证书名称：二级建造师" in text and "专业：水利水电工程" in text
"""填充虚构的演示投标人资料（测试模板，全部为虚构数据）。

用途：演示 / 测试环境下，企业资料库只有单行 BidderProfile(id=1)，
本脚本可重复执行，将该行补齐为覆盖服装采购、防汛物资、信息化服务等
演示项目的虚构模板资料。不会修改任何招标项目数据。

运行：
    .venv\\Scripts\\python.exe demo\\seed_demo_bidder.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.db import SessionLocal  # noqa: E402
from app.core.models import BidderProfile  # noqa: E402

COMPANY_NAME = "北京示例环境科技有限公司"

PROFILE_FIELDS: dict[str, str] = {
    # 基础工商与联系人
    "company_name": COMPANY_NAME,
    "credit_code": "91110108MA01TEST2X",
    "legal_rep": "张三",
    "address": "北京市海淀区示例路 1 号",
    "bank_name": "中国工商银行北京示例支行",
    "bank_account": "0200001234567890123",
    "phone": "010-88886666",
    "email": "bid@example.com",
    "company_type": "有限责任公司",
    "registered_capital": "1000 万元",
    "established_at": "2016-04-18",
    "business_scope": (
        "服装设计、生产与销售；制式服装、工装及校服定制；防汛抗旱物资、应急救援物资销售；"
        "水利水电工程施工总承包；市政公用工程施工；信息系统集成与智慧城市运营服务；"
        "环境技术咨询与检测服务；会务及职工活动策划与执行；环保设备销售与运维。"
    ),
    "small_enterprise_type": "小型企业",
    "qualification": (
        "水利水电工程施工总承包三级；环保工程专业承包三级；企业信用等级 AAA（演示）"
    ),
    "qualification_no": "D31101TEST / D31102TEST",
    "qualification_expiry": "2029-12-31",
    "safety_cert_no": "（京）JZ 安许证字〔2024〕TEST01",
    "safety_cert_expiry": "2027-12-31",
    "iso_cert": "ISO 9001 / ISO 14001 / ISO 45001",
    "postal_code": "100080",
    "bank_branch_no": "102100000123",
    "office_address": "北京市海淀区示例路 1 号 3 层",
    "authorized_rep": "李四",
    "contact_person": "王芳",
    "employees": "86",
    "annual_revenue": "2800 万元",
    "total_assets": "1950 万元",
    "industry": "服装制造与批发业",
    "product_name": "制式服装、防汛抗旱物资、水利水电工程施工、智慧城管信息化服务",
    "manufacturer": COMPANY_NAME,
    "factory_address": "北京市海淀区示例路 1 号",
    "component_cost_ratio": "100%",
    "key_component": "服装面料与辅料、防汛物资包装、信息化平台组件",
    "key_process": "设计打版、面料采购、裁剪缝制、质检包装、仓储配送及售后服务",
    "product_cost_ratio": "100",
    "disabled_welfare_unit": "否",
    # 扩展字段（全部为演示数据）
    "company_name_en": "Beijing Example Environment Technology Co., Ltd.",
    "business_term": "2016-04-18 至 长期",
    "registration_authority": "北京市海淀区市场监督管理局",
    "company_website": "https://www.example-zhibiao.test",
    "fax": "010-88886667",
    "bidder_role": "制造商 / 服务商",
    "legal_rep_id_no": "11010819800101TEST",
    "legal_rep_phone": "13800000001",
    "office_postal_code": "100080",
    "qualification_authority": "北京市海淀区示例资质发证机构（演示）",
    "qualification_issue_date": "2024-06-01",
    "iso_cert_no": "ISO-TEST-2024-0001",
    "iso_cert_expiry": "2027-05-31",
    "credit_rating": "AAA",
    "tax_credit_level": "A 级",
    "social_insurance_count": "86",
    "no_major_violation": "是",
    "bank_address": "北京市海淀区示例路 1 号",
    "basic_account_license_no": "J110108TEST001",
    "authorized_rep_title": "商务经理",
    "authorized_rep_phone": "13800000002",
    "authorization_valid_until": "2027-12-31",
    "contact_department": "投标管理部",
    "contact_title": "投标主管",
    "audit_report_note": "近三年年度财务报表及审计报告齐全（演示数据）",
    "debt_ratio": "32%",
    "bank_credit_line": "500 万元",
    "credit_proof_note": "开户行资信证明在有效期内（演示数据）",
    "product_brand": "示例",
    "product_model": "服装类 / 防汛物资类 / 软件服务类（按项目定制）",
    "product_origin": "北京市",
    "executive_standard": "GB/T 2660、GB/T 1335、GB/T 20991 等（演示）",
    "production_license_no": "京服生产备字〔2024〕TEST01",
    "inspection_report_no": "JC-TEST-2026-001",
    "warranty_period": "服装类 2 年；防汛物资按招标文件要求",
    "supply_cycle": "合同签订后 20 日内分批交付",
    "capacity_note": "服装月产能约 5 万件（演示），具备防汛物资现货储备与应急调拨能力",
    "local_service_address": "北京市海淀区示例路 1 号 3 层（可按项目派驻服务）",
    "local_service_phone": "010-88886699",
    "after_sales_count": "12",
}

PERFORMANCES = [
    {
        "name": "某市公安局 2025 年制式服装采购项目",
        "purchaser": "某市公安局（演示）",
        "contract_no": "HT-TEST-2025-FZ01",
        "amount": "568 万元",
        "signed_at": "2025-05-12",
        "completed_at": "2025-09-20",
        "acceptance_at": "2025-09-20",
        "subject": "制式服装（常服、执勤服、衬衣及配饰）",
        "is_similar": "是",
        "proof": "合同关键页 + 验收证明（演示）",
        "contact": "陈经理 13800000003",
    },
    {
        "name": "某区教育局 2024 年中小学生校服采购项目",
        "purchaser": "某区教育局（演示）",
        "contract_no": "HT-TEST-2024-XF02",
        "amount": "228 万元",
        "signed_at": "2024-06-18",
        "completed_at": "2024-08-25",
        "acceptance_at": "2024-08-25",
        "subject": "中小学生夏季、秋季校服",
        "is_similar": "是",
        "proof": "中标通知书 + 验收证明（演示）",
        "contact": "赵老师 13800000004",
    },
    {
        "name": "某国企 2025 年职工工装定制项目",
        "purchaser": "某国有企业（演示）",
        "contract_no": "HT-TEST-2025-GZ03",
        "amount": "96 万元",
        "signed_at": "2025-03-08",
        "completed_at": "2025-06-15",
        "acceptance_at": "2025-06-15",
        "subject": "防静电工装、春秋工作服",
        "is_similar": "是",
        "proof": "合同关键页 + 验收证明（演示）",
        "contact": "刘主管 13800000005",
    },
    {
        "name": "某市应急管理局 2025 年防汛抗旱物资采购项目",
        "purchaser": "某市应急管理局（演示）",
        "contract_no": "HT-TEST-2025-FX04",
        "amount": "386 万元",
        "signed_at": "2025-04-10",
        "completed_at": "2025-07-30",
        "acceptance_at": "2025-07-30",
        "subject": "抢险救援物资、排涝设备及仓储调配服务",
        "is_similar": "是",
        "proof": "合同关键页 + 验收证明（演示）",
        "contact": "周科长 13800000006",
    },
    {
        "name": "某区智慧城管信息化平台建设及运维项目",
        "purchaser": "某区城市管理局（演示）",
        "contract_no": "HT-TEST-2024-ZH05",
        "amount": "680 万元",
        "signed_at": "2024-09-01",
        "completed_at": "2025-12-10",
        "acceptance_at": "2025-12-10",
        "subject": "智慧城管平台开发、数据治理与三年运维",
        "is_similar": "是",
        "proof": "合同关键页 + 验收报告（演示）",
        "contact": "孙主任 13800000007",
    },
    {
        "name": "某镇农村供水管网改造工程施工项目",
        "purchaser": "某镇人民政府（演示）",
        "contract_no": "HT-TEST-2024-GS07",
        "amount": "820 万元",
        "signed_at": "2024-03-15",
        "completed_at": "2024-11-20",
        "acceptance_at": "2024-11-20",
        "subject": "农村供水管网改造及附属构筑物施工",
        "is_similar": "是",
        "proof": "合同关键页 + 竣工验收证明（演示）",
        "contact": "于工 13800000009",
    },
    {
        "name": "某区总工会 2025 年职工会员普惠活动执行项目",
        "purchaser": "某区总工会（演示）",
        "contract_no": "HT-TEST-2025-PH08",
        "amount": "156 万元",
        "signed_at": "2025-02-10",
        "completed_at": "2025-12-05",
        "acceptance_at": "2025-12-05",
        "subject": "职工会员普惠活动策划、慰问品采购分装与配送服务",
        "is_similar": "是",
        "proof": "合同关键页 + 验收证明（演示）",
        "contact": "何老师 13800000010",
    },
    {
        "name": "某园区职工会员普惠活动服务项目",
        "purchaser": "某园区管委会（演示）",
        "contract_no": "HT-TEST-2023-PH06",
        "amount": "126 万元",
        "signed_at": "2024-01-15",
        "completed_at": "2025-06-30",
        "acceptance_at": "2025-06-30",
        "subject": "职工普惠活动策划、慰问品采购分装与配送服务",
        "is_similar": "是",
        "proof": "合同关键页 + 验收证明（演示）",
        "contact": "王老师 13800000008",
    },
]

PERSONNEL = [
    {
        "name": "张建国",
        "role": "项目经理",
        "cert_name": "水利水电工程专业二级建造师注册证书、水行政主管部门 B 类安全生产考核合格证书（演示）",
        "cert_no": "京 21120240012345 / 水安B（2024）TEST02",
        "cert_expiry": "2028-12-31",
        "major": "水利水电工程",
        "title": "高级工程师",
        "education": "本科",
        "work_years": "15",
        "social_security_months": "86",
        "phone": "13800000011",
    },
    {
        "name": "马国强",
        "role": "企业主要负责人",
        "cert_name": "水行政主管部门 A 类安全生产考核合格证书（演示）",
        "cert_no": "水安A（2024）TEST01",
        "cert_expiry": "2027-12-31",
        "major": "水利水电工程",
        "title": "高级工程师",
        "education": "本科",
        "work_years": "22",
        "social_security_months": "120",
        "phone": "13800000019",
    },
    {
        "name": "李文博",
        "role": "技术负责人",
        "cert_name": "高级工程师（演示）",
        "cert_no": "京职改 2023-0876",
        "cert_expiry": "2029-06-30",
        "major": "纺织工程",
        "title": "高级工程师",
        "education": "硕士",
        "work_years": "12",
        "social_security_months": "72",
        "phone": "13800000012",
    },
    {
        "name": "王海峰",
        "role": "安全管理人员",
        "cert_name": "水行政主管部门 C 类安全生产考核合格证书（演示）",
        "cert_no": "水安C（2024）TEST03",
        "cert_expiry": "2027-09-30",
        "major": "水利水电工程",
        "title": "工程师",
        "education": "本科",
        "work_years": "10",
        "social_security_months": "60",
        "phone": "13800000013",
    },
    {
        "name": "赵敏",
        "role": "质量负责人",
        "cert_name": "质量管理体系内审员（演示）",
        "cert_no": "京质培 2024-0231",
        "cert_expiry": "2028-06-30",
        "major": "服装设计与工程",
        "title": "工程师",
        "education": "本科",
        "work_years": "9",
        "social_security_months": "54",
        "phone": "13800000014",
    },
    {
        "name": "刘洋",
        "role": "售后服务负责人",
        "cert_name": "售后服务管理师（演示）",
        "cert_no": "京服培 2024-0567",
        "cert_expiry": "2028-09-30",
        "major": "工商管理",
        "title": "经济师",
        "education": "本科",
        "work_years": "8",
        "social_security_months": "48",
        "phone": "13800000015",
    },
    {
        "name": "陈晓东",
        "role": "商务负责人",
        "cert_name": "招标采购从业人员培训证书（演示）",
        "cert_no": "京商培 2023-0189",
        "cert_expiry": "2027-12-31",
        "major": "市场营销",
        "title": "经济师",
        "education": "本科",
        "work_years": "11",
        "social_security_months": "66",
        "phone": "13800000016",
    },
    {
        "name": "周婷",
        "role": "服装质检员",
        "cert_name": "纺织品检验员（演示）",
        "cert_no": "京纺检 2024-0312",
        "cert_expiry": "2028-03-31",
        "major": "纺织品检验与贸易",
        "title": "助理工程师",
        "education": "大专",
        "work_years": "6",
        "social_security_months": "42",
        "phone": "13800000017",
    },
    {
        "name": "孙浩",
        "role": "信息化技术负责人",
        "cert_name": "信息系统项目管理师（演示）",
        "cert_no": "京信管 2023-0456",
        "cert_expiry": "2028-11-30",
        "major": "计算机科学与技术",
        "title": "高级工程师",
        "education": "硕士",
        "work_years": "10",
        "social_security_months": "58",
        "phone": "13800000018",
    },
]

PRODUCTS = [
    {
        "name": "制式服装 / 工装 / 校服",
        "manufacturer": COMPANY_NAME,
        "factory_address": "北京市海淀区示例路 1 号",
    },
    {
        "name": "防汛抗旱及应急救援物资",
        "manufacturer": COMPANY_NAME,
        "factory_address": "北京市海淀区示例路 1 号",
    },
    {
        "name": "智慧城管信息化平台及运维服务",
        "manufacturer": COMPANY_NAME,
        "factory_address": "北京市海淀区示例路 1 号",
    },
]


def seed() -> None:
    with SessionLocal() as session:
        bidder = session.get(BidderProfile, 1)
        if bidder is None:
            bidder = BidderProfile(id=1)
            session.add(bidder)
        for key, value in PROFILE_FIELDS.items():
            setattr(bidder, key, value)
        extra = dict(bidder.extra or {})
        extra.update(
            {
                "industry": PROFILE_FIELDS["industry"],
                "employees": 86,
                "products": PRODUCTS,
                "total_assets": PROFILE_FIELDS["total_assets"],
                "annual_revenue": PROFILE_FIELDS["annual_revenue"],
                "product_cost_ratio": PROFILE_FIELDS["product_cost_ratio"],
                "performances": PERFORMANCES,
                "personnel": PERSONNEL,
            }
        )
        bidder.extra = extra
        session.commit()
        print(f"演示投标人资料已补齐：{COMPANY_NAME}（业绩 {len(PERFORMANCES)} 条，人员 {len(PERSONNEL)} 名）")


if __name__ == "__main__":
    seed()

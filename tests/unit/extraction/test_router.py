"""抽取路由：政府采购常见章名也要能路由到对应模块。"""

from __future__ import annotations

from app.extraction.router import route
from app.parsing.dto import ParsedPage, ParsedSection, ParsedTender


def _tender(sections: list[tuple[str, int, int]], page_count: int = 120) -> ParsedTender:
    return ParsedTender(
        source="test.pdf",
        page_count=page_count,
        sections=[
            ParsedSection(seq=i + 1, title=title, start_page=start, end_page=end)
            for i, (title, start, end) in enumerate(sections)
        ],
    )


def test_routes_review_method_standards_to_scoring() -> None:
    parsed = _tender(
        [
            ("第一章 招标公告", 1, 4),
            ("第二章 供应商须知前附表", 5, 8),
            ("第六章 评审方法和标准", 41, 52),
            ("第八章 投标文件格式", 60, 75),
        ]
    )
    routes = route(parsed)
    assert set(range(41, 53)) <= set(routes["scoring"])
    assert set(range(60, 76)) <= set(routes["format"])


def test_routes_qualification_review_and_supplier_notice() -> None:
    parsed = _tender(
        [
            ("第一章 招标公告", 1, 3),
            ("第二章 投标供应商须知", 4, 12),
            ("第六章 资格审查与评审标准", 79, 85),
        ]
    )
    routes = route(parsed)
    assert set(range(79, 86)) <= set(routes["scoring"])
    assert set(range(4, 13)) <= set(routes["submission"])
    # 须知章开头几页仍然喂给 basic / qualification 抽前附表与资格条件
    assert set(range(4, 13)) & set(routes["basic"])
    assert set(range(4, 13)) & set(routes["qualification"])


def test_format_section_includes_nested_subsection_pages() -> None:
    """第八章 只有一级书签占首页（目录页），各格式表单挂在二级书签下，页要一起路由。"""
    parsed = ParsedTender(
        source="test.pdf",
        page_count=120,
        sections=[
            ParsedSection(seq=1, level=1, title="第七章 合同条款", start_page=50, end_page=59),
            ParsedSection(seq=2, level=1, title="第八章 投标文件格式", start_page=60, end_page=60),
            ParsedSection(seq=3, level=2, title="一、投标函", start_page=61, end_page=62),
            ParsedSection(seq=4, level=2, title="二、开标一览表", start_page=63, end_page=63),
            ParsedSection(seq=5, level=2, title="六、符合性审查响应详情", start_page=87, end_page=94),
            ParsedSection(seq=6, level=1, title="附件 澄清说明", start_page=100, end_page=110),
        ],
    )
    routes = route(parsed)
    assert set(range(60, 95)) <= set(routes["format"])
    assert 100 not in routes["format"]


def test_contract_format_section_is_not_format_route() -> None:
    parsed = _tender([("第九章 合同条款及格式", 80, 90)])
    routes = route(parsed)
    assert routes["format"] == []


def test_qualification_requirements_inside_tender_announcement_are_routed() -> None:
    """「第一章 招标公告」里的「二、申请人的资格要求」也要喂给资格抽取模块。"""
    parsed = ParsedTender(
        source="test.pdf",
        page_count=10,
        sections=[
            ParsedSection(seq=1, title="第一章 招标公告", start_page=6, end_page=10),
            ParsedSection(seq=2, title="第二章 投标须知", start_page=11, end_page=30),
        ],
        pages=[
            ParsedPage(page_no=7, text="一、项目基本情况"),
            ParsedPage(page_no=8, text="二、申请人的资格要求\n1.具有独立承担民事责任的能力"),
            ParsedPage(page_no=9, text="1.1 提供营业执照扫描件；1.4 提供社保缴纳凭据"),
            ParsedPage(page_no=10, text="七、联系方式"),
        ],
    )
    routes = route(parsed)
    assert {8, 9} <= set(routes["qualification"])
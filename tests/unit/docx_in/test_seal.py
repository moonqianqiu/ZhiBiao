"""红色印章检测：真渲一张带红章的页，看能不能检出、能否定到页。"""

from __future__ import annotations

import pymupdf

from app.docx_in import seal


def _page_with_seal(doc: pymupdf.Document) -> None:
    page = doc.new_page()
    page.insert_text((72, 100), "投标函：我方参加本项目投标，报价 300 万元。", fontsize=14)
    page.draw_circle(pymupdf.Point(430, 700), 56, color=(0.85, 0.1, 0.1), width=5)
    page.insert_text((398, 704), "某某公司", fontsize=12, color=(0.85, 0.1, 0.1))
    page.insert_text((408, 724), "专用章", fontsize=12, color=(0.85, 0.1, 0.1))


def test_detects_red_seal() -> None:
    doc = pymupdf.open()
    _page_with_seal(doc)
    pix = doc[0].get_pixmap(dpi=50)
    found = seal.detect(pix, dpi=50)
    assert found, "画上去的红章应该能检出"
    assert 24 <= found[0]["w_mm"] <= 62


def test_ignores_plain_text_page() -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 100), "这是一页没有任何红色标记的正文。", fontsize=14)
    assert seal.detect(page.get_pixmap(dpi=50), dpi=50) == []


def test_ignores_red_underline_band() -> None:
    """整行红字/红条不是章：长宽比差太远。"""
    doc = pymupdf.open()
    page = doc.new_page()
    page.draw_rect(pymupdf.Rect(60, 200, 520, 214), color=None, fill=(0.85, 0.1, 0.1))
    assert seal.detect(page.get_pixmap(dpi=50), dpi=50) == []


def test_scan_pdf_reports_page_numbers(tmp_path) -> None:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 100), "封面", fontsize=14)
    _page_with_seal(doc)
    path = tmp_path / "bid.pdf"
    doc.save(str(path))

    pages, note = seal.scan_pdf(path, [1, 2])
    assert pages == [2], "章在第二页"
    assert note is None


def test_scan_pdf_survives_broken_file(tmp_path) -> None:
    path = tmp_path / "broken.pdf"
    path.write_bytes(b"not a pdf")
    pages, note = seal.scan_pdf(path, [1])
    assert pages == []
    assert note
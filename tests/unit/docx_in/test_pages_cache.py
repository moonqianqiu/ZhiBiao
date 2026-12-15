"""体检渲染缓存：同一个 docx 只让 LibreOffice 渲一次，换内容必须重新渲。"""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from app.docx_in import pages


def _fake_pdf(out_dir: Path, stem: str) -> Path:
    pdf = out_dir / f"{stem}.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 100), "BID DOC")  # 内置字体只认西文，标题用英文即可
    doc.save(str(pdf))
    doc.close()
    return pdf


@pytest.fixture()
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(pages, "_cache_dir", lambda: tmp_path / "cache")
    calls: list[str] = []

    def fake_convert(docx_path, out_dir=None):
        calls.append(Path(docx_path).name)
        return _fake_pdf(Path(out_dir), Path(docx_path).stem)

    monkeypatch.setattr(pages, "convert_to_pdf", fake_convert)
    return calls


def test_second_locate_reuses_render(cache) -> None:
    first = pages.locate(b"docx-v1", ["BID DOC"])
    second = pages.locate(b"docx-v1", ["BID DOC"])

    assert len(cache) == 1, "同一个文件不该渲两次"
    assert (first.render_cache, second.render_cache) == ("miss", "hit")
    assert first.page_count == second.page_count == 1
    assert first.pages == second.pages == [1]


def test_different_content_renders_again(cache) -> None:
    pages.locate(b"docx-v1", ["BID DOC"])
    pages.locate(b"docx-v2", ["BID DOC"])

    assert len(cache) == 2


def test_prune_keeps_newest(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(pages, "_cache_dir", lambda: tmp_path)
    for index in range(5):
        path = tmp_path / f"{index}.pdf"
        path.write_bytes(b"x")
        path.touch()
        # 拉开 mtime，避免同秒排序不稳
        import os

        os.utime(path, (1_700_000_000 + index, 1_700_000_000 + index))

    pages._prune_cache(limit=2)

    left = sorted(p.name for p in tmp_path.glob("*.pdf"))
    assert left == ["3.pdf", "4.pdf"]
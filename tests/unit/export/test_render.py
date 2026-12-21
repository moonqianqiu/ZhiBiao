"""渲染后端选择与 auto 回退：不真跑 Word/LibreOffice。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.docx_in import pages
from app.export import render


def test_auto_prefers_word(monkeypatch) -> None:
    monkeypatch.setattr(render, "_preference", lambda: "auto")
    monkeypatch.setattr(render, "word_available", lambda: True)
    monkeypatch.setattr(render, "wps_available", lambda: False)
    monkeypatch.setattr(render, "libreoffice_available", lambda: True)
    assert render.resolve_backends() == ["word", "libreoffice"]
    assert render.backend_tag() == "word"


def test_auto_uses_wps_between_word_and_libreoffice(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(render, "_preference", lambda: "auto")
    monkeypatch.setattr(render, "word_available", lambda: True)
    monkeypatch.setattr(render, "wps_available", lambda: True)
    monkeypatch.setattr(render, "libreoffice_available", lambda: True)
    assert render.resolve_backends() == ["word", "wps", "libreoffice"]
    calls: list[str] = []

    def fail_word(docx_path, pdf_path):
        calls.append("word")
        raise RuntimeError("Word COM 不可用")

    def ok_wps(docx_path, pdf_path):
        calls.append("wps")
        Path(pdf_path).write_bytes(b"%PDF-1.4")

    monkeypatch.setattr(render, "_convert_with_word", fail_word)
    monkeypatch.setattr(render, "_convert_with_wps", ok_wps)
    out = render.convert_to_pdf(tmp_path / "dummy.docx", tmp_path)
    assert calls == ["word", "wps"]
    assert out.name == "dummy.pdf" and out.exists()


def test_explicit_wps_backend(monkeypatch) -> None:
    monkeypatch.setattr(render, "_preference", lambda: "wps")
    monkeypatch.setattr(render, "wps_available", lambda: True)
    monkeypatch.setattr(render, "word_available", lambda: True)
    monkeypatch.setattr(render, "libreoffice_available", lambda: True)
    assert render.resolve_backends() == ["wps"]
    assert render.backend_tag() == "wps"
    monkeypatch.setattr(render, "wps_available", lambda: False)
    assert render.resolve_backends() == []


def test_auto_falls_back_to_libreoffice(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(render, "_preference", lambda: "auto")
    monkeypatch.setattr(render, "word_available", lambda: True)
    monkeypatch.setattr(render, "wps_available", lambda: False)
    monkeypatch.setattr(render, "libreoffice_available", lambda: True)
    calls: list[str] = []

    def fail_word(docx_path, pdf_path):
        calls.append("word")
        raise RuntimeError("Word 转 PDF 失败：COM 被占用")

    def ok_lo(docx_path, out_dir):
        calls.append("libreoffice")
        (Path(out_dir) / (Path(docx_path).stem + ".pdf")).write_bytes(b"%PDF-1.4")

    monkeypatch.setattr(render, "_convert_with_word", fail_word)
    monkeypatch.setattr(render, "_convert_with_libreoffice", ok_lo)
    out = render.convert_to_pdf(tmp_path / "dummy.docx", tmp_path)
    assert calls == ["word", "libreoffice"]
    assert out.name == "dummy.pdf" and out.exists()


def test_explicit_backend_only(monkeypatch) -> None:
    monkeypatch.setattr(render, "_preference", lambda: "libreoffice")
    monkeypatch.setattr(render, "word_available", lambda: True)
    monkeypatch.setattr(render, "libreoffice_available", lambda: False)
    assert render.resolve_backends() == []
    monkeypatch.setattr(render, "libreoffice_available", lambda: True)
    assert render.resolve_backends() == ["libreoffice"]


def test_no_backend_raises_clear_error(monkeypatch) -> None:
    monkeypatch.setattr(render, "_preference", lambda: "auto")
    monkeypatch.setattr(render, "word_available", lambda: False)
    monkeypatch.setattr(render, "wps_available", lambda: False)
    monkeypatch.setattr(render, "libreoffice_available", lambda: False)
    assert render.backend_tag() == "none"
    with pytest.raises(RuntimeError, match="没有可用的 docx 转 PDF 后端"):
        render.convert_to_pdf("dummy.docx")


def test_render_cache_key_differs_by_backend(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(pages, "_cache_dir", lambda: tmp_path)
    monkeypatch.setattr(pages, "backend_tag", lambda: "word")
    word_key = pages._cached_pdf(b"same-docx")
    monkeypatch.setattr(pages, "backend_tag", lambda: "libreoffice")
    lo_key = pages._cached_pdf(b"same-docx")
    assert word_key != lo_key
    assert word_key.name.endswith("-word.pdf")
    assert lo_key.name.endswith("-libreoffice.pdf")
"""渲染后端选择与 auto 回退：不真跑 Word/LibreOffice。"""

from __future__ import annotations

import zipfile
from pathlib import Path
from types import SimpleNamespace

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


def test_refresh_toc_fields_replaces_docx_after_wps_update(monkeypatch, tmp_path) -> None:
    docx = tmp_path / "final.docx"
    docx.write_bytes(b"original")
    monkeypatch.setattr(render.sys, "platform", "win32")
    monkeypatch.setattr(render, "_powershell_exe", lambda: "powershell.exe")
    monkeypatch.setattr(render, "wps_available", lambda: True)
    seen: dict[str, Path] = {}

    def fake_run(cmd, capture_output, timeout):
        target = Path(cmd[cmd.index("-Docx") + 1])
        seen["target"] = target
        assert target != docx and target.parent == tmp_path
        assert target.read_bytes() == b"original"
        with zipfile.ZipFile(target, "w") as zf:
            zf.writestr("word/document.xml", "<w:document/>")
        return SimpleNamespace(returncode=0, stdout=b"TOC_UPDATED=1\n", stderr=b"")

    monkeypatch.setattr(render.subprocess, "run", fake_run)
    assert render.refresh_toc_fields(docx) is True
    assert not seen["target"].exists()
    with zipfile.ZipFile(docx) as zf:
        assert "word/document.xml" in zf.namelist()
    assert list(tmp_path.glob("*.toc-*.docx")) == []


def test_refresh_toc_fields_keeps_original_when_wps_fails(monkeypatch, tmp_path) -> None:
    docx = tmp_path / "final.docx"
    docx.write_bytes(b"original")
    monkeypatch.setattr(render.sys, "platform", "win32")
    monkeypatch.setattr(render, "_powershell_exe", lambda: "powershell.exe")
    monkeypatch.setattr(render, "wps_available", lambda: True)

    def fake_fail(cmd, capture_output, timeout):
        return SimpleNamespace(returncode=1, stdout=b"", stderr=b"TOC error")

    monkeypatch.setattr(render.subprocess, "run", fake_fail)
    assert render.refresh_toc_fields(docx) is False
    assert docx.read_bytes() == b"original"
    assert list(tmp_path.glob("*.toc-*.docx")) == []


def test_refresh_toc_fields_skips_when_wps_unavailable(monkeypatch, tmp_path) -> None:
    docx = tmp_path / "final.docx"
    docx.write_bytes(b"original")
    monkeypatch.setattr(render.sys, "platform", "win32")
    monkeypatch.setattr(render, "wps_available", lambda: False)

    def should_not_run(*args, **kwargs):
        raise AssertionError("WPS 不可用时不应启动或查找 PowerShell")

    monkeypatch.setattr(render, "_powershell_exe", should_not_run)
    monkeypatch.setattr(render.subprocess, "run", should_not_run)
    assert render.refresh_toc_fields(docx) is False
    assert docx.read_bytes() == b"original"


def test_render_cache_key_differs_by_backend(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(pages, "_cache_dir", lambda: tmp_path)
    monkeypatch.setattr(pages, "backend_tag", lambda: "word")
    word_key = pages._cached_pdf(b"same-docx")
    monkeypatch.setattr(pages, "backend_tag", lambda: "libreoffice")
    lo_key = pages._cached_pdf(b"same-docx")
    assert word_key != lo_key
    assert word_key.name.endswith("-word.pdf")
    assert lo_key.name.endswith("-libreoffice.pdf")
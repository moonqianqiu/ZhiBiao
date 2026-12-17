"""docx → PDF 渲染后端：Windows 上优先本机 Word COM，其次 LibreOffice。

渲染只服务于「需要真实分页」的三件事：目录页码回填、导出后页码核对（R19）、
标书体检的页码定位与红章检测。核心的 docx 生成与规则检查不依赖渲染器；
两个后端都没有时由调用方降级（R19 无法核验、体检不给页码、结论照常出）。

后端选择由 `RENDER_BACKEND` 控制：
- auto（默认）：按 word → libreoffice 顺序尝试，前一个失败自动换下一个
- word / libreoffice：只用指定的那一个
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from app.config import get_settings

WORD = "word"
LIBREOFFICE = "libreoffice"

_PS1 = Path(__file__).with_name("word_to_pdf.ps1")


def _powershell_exe() -> str | None:
    # Word 的 COM 自动化走 Windows PowerShell 5.1 最稳（pwsh 7 的 COM 绑定有差异）
    for name in ("powershell.exe", "powershell", "pwsh"):
        found = shutil.which(name)
        if found:
            return found
    return None


def word_available() -> bool:
    """本机是否能走 Word COM：Windows + Word 已注册 + 有 PowerShell。"""
    if sys.platform != "win32":
        return False
    if not _powershell_exe():
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"Word.Application\CLSID"):
            return True
    except OSError:
        return False


def libreoffice_exe() -> Path | None:
    """找 LibreOffice：环境变量 ZHIBIAO_SOFFICE → 项目内便携版 → PATH 上的 libreoffice_bin。"""
    env = os.environ.get("ZHIBIAO_SOFFICE")
    if env and Path(env).exists():
        return Path(env)
    root = Path(__file__).resolve().parents[2]
    candidate = root / "tools" / "libreoffice" / "extracted" / "program" / "soffice.exe"
    if candidate.exists():
        return candidate
    name = get_settings().libreoffice_bin or "soffice"
    found = shutil.which(name)
    return Path(found) if found else None


def libreoffice_available() -> bool:
    return libreoffice_exe() is not None


def _preference() -> str:
    return (get_settings().render_backend or "auto").strip().lower()


def resolve_backends() -> list[str]:
    """按配置与可用性给出本次可尝试的后端顺序。"""
    pref = _preference()
    if pref == "none":
        return []
    if pref == WORD:
        return [WORD] if word_available() else []
    if pref in (LIBREOFFICE, "lo"):
        return [LIBREOFFICE] if libreoffice_available() else []
    out: list[str] = []
    if word_available():
        out.append(WORD)
    if libreoffice_available():
        out.append(LIBREOFFICE)
    return out


def backend_tag() -> str:
    """当前首选后端名，用于渲染缓存键：不同后端的排版结果不能互相复用。"""
    backends = resolve_backends()
    return backends[0] if backends else "none"


def _decode(raw: bytes) -> str:
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def _convert_with_word(docx_path: Path, pdf_path: Path) -> None:
    ps = _powershell_exe()
    if ps is None or not _PS1.exists():
        raise RuntimeError("找不到 PowerShell 或 word_to_pdf.ps1")
    if pdf_path.exists():
        pdf_path.unlink()
    env = {
        **os.environ,
        "ZHIBIAO_WORD_IN": str(docx_path.resolve()),
        "ZHIBIAO_WORD_OUT": str(pdf_path.resolve()),
    }
    timeout = get_settings().word_timeout_seconds
    try:
        proc = subprocess.run(
            [ps, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(_PS1)],
            env=env,
            capture_output=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"Word 转 PDF 超时（>{timeout}s）") from exc
    if proc.returncode != 0 or not pdf_path.exists():
        detail = _decode(proc.stderr or b"").strip() or _decode(proc.stdout or b"").strip()
        raise RuntimeError(f"Word 转 PDF 失败：{detail[:500] or '未产出 PDF'}")


def _convert_with_libreoffice(docx_path: Path, out_dir: Path) -> None:
    exe = libreoffice_exe()
    if exe is None:
        raise RuntimeError("找不到 LibreOffice：设置环境变量 ZHIBIAO_SOFFICE 指向 soffice.exe")
    profile = Path(os.environ.get("TEMP", "/tmp")) / "zhibiao_lo_profile"
    try:
        subprocess.run(
            [
                str(exe),
                f"-env:UserInstallation=file:///{profile.as_posix()}",
                "--headless",
                "--norestore",
                "--convert-to",
                "pdf",
                "--outdir",
                str(out_dir),
                str(docx_path),
            ],
            check=True,
            capture_output=True,
            timeout=180,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("LibreOffice 转 PDF 超时（>180s）") from exc


def convert_to_pdf(docx_path: str | Path, out_dir: str | Path | None = None) -> Path:
    """把 docx 渲染成 PDF，返回 PDF 路径。auto 模式下前一个后端失败会换下一个。"""
    docx_path = Path(docx_path)
    out_dir = Path(out_dir or docx_path.parent)
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / (docx_path.stem + ".pdf")

    backends = resolve_backends()
    if not backends:
        raise RuntimeError(
            "没有可用的 docx 转 PDF 后端：本机装 Word，或安装 LibreOffice（ZHIBIAO_SOFFICE 指向 soffice.exe）"
        )

    errors: list[str] = []
    for backend in backends:
        if target.exists():
            target.unlink()
        try:
            if backend == WORD:
                _convert_with_word(docx_path, target)
            else:
                _convert_with_libreoffice(docx_path, out_dir)
            if target.exists():
                return target
            errors.append(f"{backend}: 没有产出 PDF")
        except Exception as exc:  # noqa: BLE001 - auto 模式换下一个后端，结果里带上原因
            errors.append(f"{backend}: {exc}")
    raise RuntimeError("docx 转 PDF 失败（" + "；".join(errors) + "）")
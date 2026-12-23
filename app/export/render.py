"""docx → PDF 渲染后端：Windows 上优先本机 Word COM，其次 WPS COM / LibreOffice。

渲染只服务于「需要真实分页」的三件事：目录页码回填、导出后页码核对（R19）、
标书体检的页码定位与红章检测。核心的 docx 生成与规则检查不依赖渲染器；
三个后端都没有时由调用方降级（R19 无法核验、体检不给页码、结论照常出）。

后端选择由 `RENDER_BACKEND` 控制：
- auto（默认）：按 word → wps → libreoffice 顺序尝试，前一个失败自动换下一个
- word / wps / libreoffice：只用指定的那一个
"""
from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import zipfile
from pathlib import Path

from app.config import get_settings

WORD = "word"
WPS = "wps"
LIBREOFFICE = "libreoffice"

_PS1 = Path(__file__).with_name("word_to_pdf.ps1")
_WPS_PS1 = Path(__file__).with_name("wps_to_pdf.ps1")
_WPS_TOC_PS1 = Path(__file__).with_name("wps_update_toc.ps1")
# WPS Writer Application Class（便携版/安装版 WPS 注册的 CLSID）
_WPS_CLSID = r"CLSID\{000209FF-0000-4B30-A977-D214852036FE}"
# LibreOffice 的 UserInstallation 不能并发共用；进程内串行化，避免锁死与缓存互相覆盖
_LO_LOCK = threading.Lock()
# WPS 是单实例 GUI 自动化服务，多个导出并发调用会互相抢焦点/文档，进程内串行化
_WPS_LOCK = threading.Lock()


def _run_libreoffice(exe: Path, profile: Path, docx_path: Path, out_dir: Path, timeout: int) -> None:
    subprocess.run(
        [
            str(exe),
            f"-env:UserInstallation={profile.as_uri()}",
            "--headless",
            "--nologo",
            "--nofirststartwizard",
            "--norestore",
            "--convert-to",
            "pdf",
            "--outdir",
            str(out_dir),
            str(docx_path),
        ],
        check=True,
        capture_output=True,
        timeout=timeout,
    )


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


def wps_exe() -> Path | None:
    """找 WPS：环境变量 ZHIBIAO_WPS → 项目内便携版 → PATH 上的 wps。"""
    env = os.environ.get("ZHIBIAO_WPS")
    if env and Path(env).exists():
        return Path(env)
    root = Path(__file__).resolve().parents[2]
    candidate = root / "tools" / "WPS Office" / "office6" / "wps.exe"
    if candidate.exists():
        return candidate
    found = shutil.which("wps")
    return Path(found) if found else None


def wps_available() -> bool:
    """本机是否能走 WPS COM：Windows + 有 wps.exe + CLSID 已注册到 LocalServer32。"""
    if sys.platform != "win32":
        return False
    if not _powershell_exe() or not _WPS_PS1.exists():
        return False
    if wps_exe() is None:
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, _WPS_CLSID + r"\LocalServer32"):
            return bool(winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, _WPS_CLSID + r"\LocalServer32"))
    except OSError:
        return False


def _preference() -> str:
    return (get_settings().render_backend or "auto").strip().lower()


def resolve_backends() -> list[str]:
    """按配置与可用性给出本次可尝试的后端顺序。"""
    pref = _preference()
    if pref == "none":
        return []
    if pref == WORD:
        return [WORD] if word_available() else []
    if pref == WPS:
        return [WPS] if wps_available() else []
    if pref in (LIBREOFFICE, "lo"):
        return [LIBREOFFICE] if libreoffice_available() else []
    out: list[str] = []
    if word_available():
        out.append(WORD)
    if wps_available():
        out.append(WPS)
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
            [
                ps,
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(_PS1),
                "-Docx",
                str(docx_path.resolve()),
                "-Pdf",
                str(pdf_path.resolve()),
            ],
            env=env,
            capture_output=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"Word 转 PDF 超时（>{timeout}s）") from exc
    if proc.returncode != 0 or not pdf_path.exists():
        detail = _decode(proc.stderr or b"").strip() or _decode(proc.stdout or b"").strip()
        raise RuntimeError(f"Word 转 PDF 失败：{detail[:500] or '未产出 PDF'}")


def _convert_with_wps(docx_path: Path, pdf_path: Path) -> None:
    ps = _powershell_exe()
    if ps is None or not _WPS_PS1.exists():
        raise RuntimeError("找不到 PowerShell 或 wps_to_pdf.ps1")
    if pdf_path.exists():
        pdf_path.unlink()
    env = {
        **os.environ,
        "ZHIBIAO_WPS_IN": str(docx_path.resolve()),
        "ZHIBIAO_WPS_OUT": str(pdf_path.resolve()),
    }
    timeout = get_settings().word_timeout_seconds
    with _WPS_LOCK:
        try:
            proc = subprocess.run(
                [
                    ps,
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(_WPS_PS1),
                    "-Docx",
                    str(docx_path.resolve()),
                    "-Pdf",
                    str(pdf_path.resolve()),
                ],
                env=env,
                capture_output=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"WPS 转 PDF 超时（>{timeout}s）") from exc
    if proc.returncode != 0 or not pdf_path.exists():
        detail = _decode(proc.stderr or b"").strip() or _decode(proc.stdout or b"").strip()
        raise RuntimeError(f"WPS 转 PDF 失败：{detail[:500] or '未产出 PDF'}")


def refresh_toc_fields(docx_path: str | Path) -> bool:
    """用 WPS COM 展开目录域并把结果写回 docx。

    导出的裸 TOC 域只有 `updateFields` 提示，WPS COM 渲染 PDF 时不会自动展开；
    这里在导出末尾主动刷新并保存，成品用任意查看器打开都有目录条目。
    无 WPS、目录刷新失败或产物损坏时不改动原文件，仍然回退到打开时更新域。
    """
    docx_path = Path(docx_path)
    if sys.platform != "win32":
        return False
    if not _WPS_TOC_PS1.exists() or not wps_available():
        return False
    ps = _powershell_exe()
    if ps is None:
        return False

    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=docx_path.parent,
            prefix=docx_path.stem + ".toc-",
            suffix=".docx",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
        shutil.copy2(docx_path, tmp_path)
        timeout = get_settings().word_timeout_seconds
        with _WPS_LOCK:
            proc = subprocess.run(
                [
                    ps,
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(_WPS_TOC_PS1),
                    "-Docx",
                    str(tmp_path.resolve()),
                ],
                capture_output=True,
                timeout=timeout,
            )
        if proc.returncode != 0 or not tmp_path.exists():
            return False
        with zipfile.ZipFile(tmp_path) as zf:
            if zf.testzip() is not None:
                return False
        os.replace(tmp_path, docx_path)
        tmp_path = None
        return True
    except (OSError, subprocess.SubprocessError, zipfile.BadZipFile):
        return False
    finally:
        if tmp_path is not None and tmp_path.exists():
            with contextlib.suppress(OSError):
                tmp_path.unlink()


def _convert_with_libreoffice(docx_path: Path, out_dir: Path) -> None:
    exe = libreoffice_exe()
    if exe is None:
        raise RuntimeError("找不到 LibreOffice：设置环境变量 ZHIBIAO_SOFFICE 指向 soffice.exe")
    # 固定 profile 才能复用字体缓存（冷启动 ~40s，热转换 ~20s）；每次全新 profile 都要重建缓存。
    # 进程内加锁串行，防止并发转换抢同一个 UserInstallation；失败时再用独立临时 profile 兜底重试。
    settings = get_settings()
    profile = settings.render_cache_dir / "lo_profile"
    profile.mkdir(parents=True, exist_ok=True)
    timeout = settings.libreoffice_timeout_seconds
    with _LO_LOCK:
        try:
            _run_libreoffice(exe, profile, docx_path, out_dir, timeout)
            return
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"LibreOffice 转 PDF 超时（>{timeout}s）") from exc
        except subprocess.CalledProcessError as first:
            fallback_profile = Path(tempfile.mkdtemp(prefix="zhibiao_lo_"))
            try:
                _run_libreoffice(exe, fallback_profile, docx_path, out_dir, timeout)
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError(f"LibreOffice 转 PDF 超时（>{timeout}s）") from exc
            except subprocess.CalledProcessError as exc:
                detail = _decode(exc.stderr or b"").strip() or _decode(exc.stdout or b"").strip()
                raise RuntimeError(
                    f"LibreOffice 转 PDF 失败：{detail[:300] or _decode(first.stderr or b'').strip()[:300] or '无输出'}"
                ) from exc
            finally:
                shutil.rmtree(fallback_profile, ignore_errors=True)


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
            elif backend == WPS:
                _convert_with_wps(docx_path, target)
            else:
                _convert_with_libreoffice(docx_path, out_dir)
            if target.exists():
                return target
            errors.append(f"{backend}: 没有产出 PDF")
        except Exception as exc:  # noqa: BLE001 - auto 模式换下一个后端，结果里带上原因
            errors.append(f"{backend}: {exc}")
    raise RuntimeError("docx 转 PDF 失败（" + "；".join(errors) + "）")
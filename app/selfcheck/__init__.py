"""读标自检：招标文件内部矛盾清单。"""

from app.selfcheck.scanner import Evidence, Finding, SelfCheckResult, scan_pages

__all__ = ["Evidence", "Finding", "SelfCheckResult", "scan_pages"]
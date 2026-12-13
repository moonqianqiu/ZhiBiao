"""导出层：把生成结果写成可直接提交的 docx。"""

from app.export.docx import export_docx, verify_docx

__all__ = ["export_docx", "verify_docx"]

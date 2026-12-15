"""读入既有 docx（标书体检用）。"""

from app.docx_in import pages
from app.docx_in.reader import DocxDoc, DocxSection, read_docx

__all__ = ["DocxDoc", "DocxSection", "pages", "read_docx"]
"""把 PDF 的前 N 页导成 PNG，给 preview_docx.ps1 用。"""

from __future__ import annotations

import sys
from pathlib import Path

import pymupdf


def main() -> int:
    if len(sys.argv) < 3:
        print("用法: render_pdf.py <pdf> <pages> [dpi]")
        return 2
    pdf_path = Path(sys.argv[1])
    pages = int(sys.argv[2])
    dpi = int(sys.argv[3]) if len(sys.argv) > 3 else 110
    out_dir = pdf_path.parent / pdf_path.stem
    out_dir.mkdir(parents=True, exist_ok=True)

    with pymupdf.open(str(pdf_path)) as doc:
        for index in range(min(pages, doc.page_count)):
            pix = doc[index].get_pixmap(dpi=dpi)
            target = out_dir / f"page-{index + 1:02d}.png"
            pix.save(str(target))
            print(f"PNG: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

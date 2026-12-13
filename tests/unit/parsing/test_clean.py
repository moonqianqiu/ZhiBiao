from app.config import Settings
from app.parsing.clean import clean_pages

CFG = Settings()


def test_removes_hash_watermark_and_keeps_text():
    raw = [
        "招标公告\n密云区太师屯镇龙潭沟供水工程\n第1页 共2页\na4106d096b3a43cf1122334455667788",
        "投标人须知\n密云区太师屯镇龙潭沟供水工程\n第2页 共2页\nffeeddccbbaa99887766554433221100",
    ]
    cleaned, warnings, _ = clean_pages(raw, CFG)
    joined = "\n".join(cleaned)
    assert "a4106d09" not in joined
    assert "密云区太师屯镇龙潭沟供水工程" not in cleaned[1] or "投标人须知" in cleaned[1]
    assert any(w.startswith("removed_hash_fragments") for w in warnings)


def test_removes_repeated_header_lines():
    pages = ["招标文件\n正文甲\n第1页" for _ in range(1)] + [
        f"招标文件\n正文{i}\n第{i}页" for i in range(2, 8)
    ]
    cleaned, _, _ = clean_pages(pages, CFG)
    assert all("招标文件" not in p for p in cleaned)
    assert "正文3" in cleaned[2]


def test_toc_page_detection():
    toc = "\n".join(f"第{i}章 某章名称 ........ {i * 3}" for i in range(1, 9))
    cleaned, _, toc_pages = clean_pages([toc, "正文内容"], CFG)
    assert toc_pages == [1]

"""对两份实盘样本的解析验收（对应 v0.1 验收 1、3）。"""

from pathlib import Path

import pytest

from app.config import Settings
from app.parsing import parse_tender

ROOT = Path(__file__).resolve().parents[2]
S1 = ROOT / "samples" / "P020260910589961384898.pdf"
S2 = ROOT / "samples" / "6055594244948.pdf"

pytestmark = pytest.mark.skipif(not S1.exists() or not S2.exists(), reason="样本 PDF 不存在")


@pytest.fixture(scope="module")
def cfg() -> Settings:
    return Settings()


def test_s2_bookmarked_tender(cfg: Settings):
    r = parse_tender(S2, cfg, with_tables=False)
    assert r.page_count == 210
    titles = [s.title for s in r.sections]
    assert len(r.sections) == 9
    assert titles[1].startswith("第一章")
    assert "投标文件格式" in titles[-1]
    assert r.sections[-1].start_page == 180
    assert r.sections[-1].detect_by == "bookmark"


def test_s1_unbookmarked_tender(cfg: Settings):
    r = parse_tender(S1, cfg, with_tables=False)
    assert r.page_count == 72
    titles = [s.title for s in r.sections]
    assert titles == [
        "投标邀请",
        "投标人须知",
        "资格审查",
        "评标程序、评标方法和评标标准",
        "采购需求",
        "拟签订的合同文本",
        "投标文件格式",
    ]
    assert r.toc_pages == [2]
    assert all(s.detect_by == "regex" for s in r.sections)


def test_watermark_is_cleaned(cfg: Settings):
    r = parse_tender(S2, cfg, with_tables=False)
    text = "\n".join(p.text for p in r.pages)
    assert "a4106d09" not in text
    assert "密云区太师屯镇龙潭沟供水工程" in text

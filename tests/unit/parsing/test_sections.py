from app.config import Settings
from app.parsing.sections import _cn_to_int, _finalize, _from_regex, _longest_increasing
from app.parsing.dto import ParsedSection

CFG = Settings()


def test_cn_to_int():
    assert _cn_to_int("一") == 1
    assert _cn_to_int("十") == 10
    assert _cn_to_int("十二") == 12
    assert _cn_to_int("二十") == 20
    assert _cn_to_int("3") == 3


def test_regex_skips_index_page_and_keeps_increasing_numbers():
    pages = [
        "第一章\n投标邀请\n正文内容在此。",  # p1
        "第一章\n第二章\n第三章\n第四章",  # p2 目录式列表，应被跳过
        "第二章\n投标人须知\n正文内容在此。",  # p3
        "见第五章《采购需求》",  # p4 正文引用，不构成标题
        "第五章\n采购需求\n正文内容在此。",  # p5
    ]
    sections, warn = _from_regex(pages, toc_pages=set(), cfg=CFG)
    assert [s.title for s in sections] == ["投标邀请", "投标人须知", "采购需求"]
    assert [s.start_page for s in sections] == [1, 3, 5]
    assert warn == []


def test_finalize_clamps_and_orders():
    secs = [
        ParsedSection(seq=9, title="B", start_page=5, end_page=99),
        ParsedSection(seq=3, title="A", start_page=2, end_page=2),
        ParsedSection(seq=4, title="C", start_page=5, end_page=5),
    ]
    out = _finalize(secs, 10)
    assert [s.seq for s in out] == [1, 2]
    assert out[0].end_page == 4
    assert out[1].end_page == 10


def test_longest_increasing_drops_out_of_order_hits():
    # 目录残余 6、7 插在 2 与 3 之间，应被丢掉
    items = [(0, 1), (1, 2), (2, 6), (3, 7), (4, 3), (5, 4)]
    keep = _longest_increasing(items)
    assert keep == {0, 1, 4, 5}

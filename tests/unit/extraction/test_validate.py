from app.extraction.validate import norm, page_ok, quote_in_page


def test_norm_removes_all_whitespace():
    assert norm("最 高\t投标\n限价") == "最高投标限价"


def test_quote_in_page_tolerates_layout_spaces():
    page = "最高投标限价：333.37 万元（人民币）"
    assert quote_in_page("最高投标限价：333.37万元", page)


def test_quote_not_found_is_false():
    assert not quote_in_page("工期：150 日历天", "工期：120 日历天")


def test_short_quote_rejected():
    assert not quote_in_page("工期", "工期：120 日历天")


def test_page_ok_bounds():
    assert page_ok(1, 10)
    assert not page_ok(0, 10)
    assert not page_ok(11, 10)
    assert not page_ok(None, 10)

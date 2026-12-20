"""字段值抓取：冒号后不能跨行把下一个标签当成值。"""

from __future__ import annotations

from app.rules._text import labeled_values


def test_labeled_values_stops_at_line_end() -> None:
    text = "项目名称：\n政府采购计划编号：XYZ-001\n项目名称：吴忠市公安局2026年机关服装采购项目"
    vals = labeled_values(text, ("项目名称", "项目名"))
    assert "政府采购计划编号：XYZ-001" not in vals
    assert vals == ["吴忠市公安局2026年机关服装采购项目"]


def test_labeled_values_keeps_same_line_value_after_spaces() -> None:
    vals = labeled_values("项目名称：  某市智慧城管建设项目（一期）\n", ("项目名称",))
    assert vals == ["某市智慧城管建设项目（一期）"]
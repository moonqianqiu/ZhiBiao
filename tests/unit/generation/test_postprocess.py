from __future__ import annotations

from app.config import get_settings
from app.generation.postprocess import postprocess


def run(body: str, target: int = 100, **kw):
    return postprocess(body, target, get_settings(), **kw)


def test_truncates_at_sentence_boundary() -> None:
    body = "第一句话说明总体安排。" * 40
    out, warnings, status = run(body, target=50)
    assert len(out) <= 50 * 1.8
    assert out.endswith("。")
    assert any("超长截断" in w for w in warnings)


def test_moderate_overflow_keeps_full_chapter_and_never_cuts_at_semicolon() -> None:
    body = "；".join(["响应流程包含分级处置"] * 120) + "。善后总结。"
    out, warnings, _ = run(body, target=600)
    assert out == body
    assert not any("超长截断" in w for w in warnings)

    far_over = "甲" * 80 + "；" + "乙" * 50 + "。"
    out2, warnings2, _ = run(far_over, target=50)
    assert not out2.endswith("；")
    assert any("超长截断" in w for w in warnings2)


def test_removes_chapter_numbering() -> None:
    out, warnings, _ = run("第三章 施工组织设计\n我方按招标文件要求组织施工。", target=100)
    assert "第三章" not in out
    assert any("编号" in w for w in warnings)


def test_normalizes_placeholders() -> None:
    out, warnings, _ = run("报价为 ______ 元，工期 XXX 天。", target=100)
    assert "______" not in out
    assert out.count("【待填写】") == 2
    assert any("占位符" in w for w in warnings)


def test_rewrites_resource_count_placeholder() -> None:
    body = "我公司拟投入本项目运输车辆共【待填写】辆，车辆类型包括厢式货车；另投入【待填写】名配送人员。"
    out, warnings, _ = run(body, target=100)
    assert "【待填写】" not in out
    assert "按项目需求配置" in out
    assert "满足项目需求的配送人员" in out
    assert any("资源数量占位" in w for w in warnings)


def test_rewrites_resource_count_after_noun() -> None:
    body = "高峰期计划投入施工人员【待填写】人，具体配备如下：管道工12人。"
    out, warnings, _ = run(body, target=100)
    assert "【待填写】" not in out
    assert "施工人员按项目需求配置" in out
    assert "按项目需求配置的人" not in out
    assert any("资源数量占位" in w for w in warnings)


def test_removes_labeled_vehicle_plate_placeholders() -> None:
    body = (
        "重型厢式货车按项目需求配置（车牌号：【待填写】），用于重型设备运输；"
        "中型厢式货车按项目需求配置（车牌号：【待填写】），用于编织布运输。"
        "另：车牌号：【待填写】，随车附行驶证。"
    )
    out, warnings, _ = run(body, target=100)
    assert "【待填写】" not in out
    assert "车牌号" not in out
    assert "（）" not in out
    assert "重型厢式货车按项目需求配置，用于重型设备运输" in out
    assert any("资源数量占位" in w for w in warnings)


def test_rewrites_placeholder_service_time() -> None:
    body = "建立24小时响应机制，对职工反馈的物资质量问题在【待填写】小时内予以处理，并做好回访记录。"
    out, warnings, _ = run(body, target=100)
    assert "【待填写】" not in out
    assert "及时予以处理" in out
    assert "在及时" not in out
    assert any("资源数量占位" in w for w in warnings)


def test_rewrites_feedback_time_placeholder() -> None:
    body = "承诺质保期内免费更换不合格产品，并在接到反馈后【待填写】小时内响应，及时完成退换货处理。"
    out, _, _ = run(body, target=100)
    assert "【待填写】" not in out
    assert "接到反馈后及时响应" in out


def test_banned_word_marks_failed() -> None:
    _, warnings, status = run("如不满足将导致废标。", target=100)
    assert status == "failed"
    assert any("禁用词" in w for w in warnings)


def test_too_short_marks_short() -> None:
    _, warnings, status = run("本方案可行。", target=1000)
    assert status == "short"
    assert any("字数不足" in w for w in warnings)


def test_clean_body_passes() -> None:
    body = "我方将按照招标文件要求配置人员与设备，确保按期完成全部工作内容。" * 5
    out, warnings, status = run(body, target=100)
    assert status == "ok"
    assert warnings == []


def test_quoted_mode_skips_length_and_banned() -> None:
    body = "投标人不具备资质的，投标无效。"
    out, warnings, status = run(body, target=1000, check_length=False, check_banned=False)
    assert status == "ok"
    assert warnings == []
    assert "投标无效" in out


def test_rewrites_day_placeholder_schedule() -> None:
    body = "合同签订后【待填写】日内完成生产备货；收到通知后【待填写】小时内启动发运；【待填写】日内完成交付。"
    out, warnings, _ = run(body, target=100)
    assert "【待填写】" not in out
    assert "合同签订后在约定工期内完成生产备货" in out
    assert "收到通知后及时启动发运" in out
    assert "在约定工期内完成交付" in out
    assert any("资源数量占位" in w for w in warnings)

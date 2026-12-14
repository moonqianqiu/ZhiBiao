from __future__ import annotations

from docx import Document

from app.export.report_docx import build_report


def sample_payload() -> dict:
    return {
        "tender": {"filename": "招标文件.pdf", "page_count": 72},
        "stats": {"rules": 24, "checks": 24, "pass": 21, "must_fix": 2, "unverifiable": 1},
        "blockers": 0,
        "issues": [
            {
                "rule_id": "R05",
                "title": "投标文件编号",
                "state": "unverifiable",
                "severity": "minor",
                "page": None,
                "message": "未找到编号",
                "suggestion": None,
                "reason": "全文无连续编号，无法判断",
            },
            {
                "rule_id": "R21",
                "title": "签字盖章",
                "state": "must_fix",
                "severity": "major",
                "page": 12,
                "message": "缺少法定代表人签字",
                "suggestion": "在投标函末尾补签字并扫描",
                "reason": None,
            },
            {
                "rule_id": "R24",
                "title": "占位符清理",
                "state": "must_fix",
                "severity": "blocker",
                "page": None,
                "message": "残留【待填写】",
                "suggestion": "按待填清单逐处替换",
                "reason": None,
                "locations": [
                    {"seq": 2, "title": "投标函", "hint": "我方报价为【待填写】元"},
                    {"seq": 3, "title": "投标函附录", "hint": "工期：【待填写：工期】"},
                    {"seq": 4, "title": "资格证明", "hint": "盖章：【待填写：公章】"},
                ],
            },
            {
                "rule_id": "R01",
                "title": "项目名称一致",
                "state": "pass",
                "severity": "major",
                "page": None,
                "message": "一致",
                "suggestion": None,
                "reason": None,
            },
        ],
        "placeholders": [
            {
                "title": "（二）投标函附录",
                "location": "表格 1 第 2 行第 3 列",
                "pattern": "【待填写】",
                "count": 2,
            }
        ],
    }


def texts(path) -> list[str]:
    doc = Document(str(path))
    out = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            out.append(" | ".join(c.text for c in row.cells))
    return out


def test_report_contains_summary_and_rows(tmp_path):
    out = tmp_path / "r.docx"
    build_report(sample_payload(), {"project_name": "某某项目"}, out)
    assert out.exists() and out.stat().st_size > 3000

    body = "\n".join(texts(out))
    assert "投标文件自查表" in body
    assert "某某项目" in body
    assert "通过 21 · 必须修 2 · 无法核验 1" in body
    # 必须修：规则号、程度、建议都要在
    assert "R21" in body and "在投标函末尾补签字并扫描" in body
    assert "阻断" in body and "重要" in body
    # 位置：两处以内写章名，多处只写章号；单点问题没有章节时给“全文”
    assert "第 2、3 章等 3 章" in body
    assert "全文" in body
    # 无法核验：必须给出原因
    assert "全文无连续编号，无法判断" in body
    # 待填清单
    assert "【待填写】" in body and "表格 1 第 2 行第 3 列" in body
    # 逐条明细覆盖全部四条
    for rid in ("R01", "R05", "R21", "R24"):
        assert rid in body


def test_blocker_blocks_submission_wording(tmp_path):
    payload = sample_payload()
    payload["blockers"] = 1
    out = tmp_path / "b.docx"
    build_report(payload, {"project_name": "某某项目"}, out)
    body = "\n".join(texts(out))
    assert "暂不可提交" in body
    assert "1 条阻断项" in body


def test_empty_project_still_renders(tmp_path):
    payload = {
        "tender": {"filename": "", "page_count": 0},
        "stats": {"rules": 0, "checks": 0, "pass": 0, "must_fix": 0, "unverifiable": 0},
        "blockers": 0,
        "issues": [],
        "placeholders": [],
    }
    out = tmp_path / "e.docx"
    build_report(payload, {"project_name": ""}, out)
    body = "\n".join(texts(out))
    assert "没有必须修项" in body
    assert "没有无法核验项" in body
    assert "没有残留占位符" in body
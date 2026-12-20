from __future__ import annotations

from docx import Document

from app.export.docx import export_docx, verify_docx


def sample_gen() -> dict:
    return {
        "sections": [
            {
                "seq": 1,
                "title": "（一）投标函",
                "strategy": "quoted",
                "body": "（招标人名称）：我方报价为【待填写】元。",
                "blocks": [
                    {"type": "text", "text": "（招标人名称）："},
                    {"type": "text", "text": "我方报价为【待填写】元。"},
                ],
            },
            {
                "seq": 2,
                "title": "（二）投标函附录",
                "strategy": "quoted",
                "body": "序号 | 条款名称 | 约定内容",
                "blocks": [
                    {
                        "type": "table",
                        "rows": [["序号", "条款名称", "约定内容"], ["1", "项目经理", "【待填写】"]],
                    }
                ],
            },
            {
                "seq": 3,
                "title": "施工组织设计",
                "strategy": "llm",
                "body": "我方按招标文件要求组织施工。\n\n配置 12 名作业人员。",
                "blocks": [
                    {"type": "text", "text": "我方按招标文件要求组织施工。"},
                    {"type": "text", "text": "配置 12 名作业人员。"},
                ],
            },
        ]
    }


def test_export_creates_docx_with_tables_and_pending_list(tmp_path) -> None:
    out = tmp_path / "bid.docx"
    path = export_docx(sample_gen(), {"project_name": "某供水工程", "project_code": "ZB-001"}, out)
    assert path.exists() and path.stat().st_size > 5000

    doc = Document(str(path))
    texts = [p.text for p in doc.paragraphs]
    assert any("某供水工程" in t for t in texts)
    assert any("待填清单" in t for t in texts)
    # 正文 1 张 + 待填清单 1 张
    assert len(doc.tables) == 2
    assert doc.tables[0].rows[0].cells[0].text == "序号"
    # 保留招标文件原编号：（一）落为二级标题，普通标题编"第X章"
    headings = [(p.style.name, p.text) for p in doc.paragraphs if p.style.name.startswith("Heading")]
    assert ("Heading 2", "（一）投标函") in headings
    assert ("Heading 1", "第一章　施工组织设计") in headings
    # 封面独立一节，页眉页脚从正文节起
    assert len(doc.sections) == 2
    assert "投标文件" in doc.sections[1].header.paragraphs[0].text


def test_verify_reports_counts(tmp_path) -> None:
    gen = sample_gen()
    path = export_docx(gen, {"project_name": "某工程"}, tmp_path / "v.docx")
    info = verify_docx(path, gen)
    assert info["tables"] == 2
    assert info["sections_expected"] == 3
    assert info["ok"] is True
    assert info["placeholders"] == 2


def test_verify_fails_when_document_empty(tmp_path) -> None:
    from docx import Document as D

    p = tmp_path / "empty.docx"
    D().save(str(p))
    info = verify_docx(p, sample_gen())
    assert info["ok"] is False


def test_title_line_keeps_body_sentence_that_mentions_section_title() -> None:
    from app.export.docx import _is_title_line

    skip = {"投标人资格声明书", "投标人资格声明书（实质性格式）"}
    body = "资格条件：满足《中华人民共和国政府采购法》第二十二条规定；提供有效营业执照等证明文件；提供符合要求的《投标人资格声明书》"
    assert _is_title_line(body, skip) is False
    assert _is_title_line("1-2 投标人资格声明书", skip) is True
    assert _is_title_line("2 授权委托书（实质性格式）", {"授权委托书", "授权委托书实质性格式"}) is True


def test_stamp_only_on_signature_lines_not_prose() -> None:
    from app.export.docx import _stamp_targets

    available = {"company_seal", "legal_rep_seal", "authorized_sign"}
    assert _stamp_targets("投标人（盖章）：北京示例环境科技有限公司", available) == {"company_seal"}
    assert _stamp_targets("法定代表人或授权代表（签字）：李四", available) == {"authorized_sign"}
    assert _stamp_targets("法定代表人（单位负责人）（签字或签章）：张三", available) == {"legal_rep_seal"}
    assert (
        _stamp_targets(
            "在授权委托书方面，我方已严格按照招标文件规定格式编制，法定代表人已签署授权委托书并签字确认，授权李四为代理人。",
            available,
        )
        == set()
    )
    assert _stamp_targets("2.若投标文件中签字之处均为法定代表人本人签署，则可不提供本《授权委托书》。", available) == set()


def test_export_injects_bidder_stamps_and_real_tables(tmp_path) -> None:
    import base64

    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
    )
    stamp = tmp_path / "seal.png"
    stamp.write_bytes(png)
    gen = {
        "sections": [
            {
                "seq": 1,
                "title": "投标文件封面",
                "strategy": "template",
                "blocks": [{"type": "text", "text": "（按招标文件格式填写：投标文件封面）"}],
            },
            {
                "seq": 2,
                "title": "投标人资格声明书",
                "strategy": "template",
                "blocks": [
                    {"type": "text", "text": "（按招标文件格式填写：投标人资格声明书）"},
                    {"type": "text", "text": "本段正文提到签字盖章，但它是普通说明文字，不应追加图片。"},
                    {"type": "text", "text": "投标人（盖章）：示例环境科技有限公司"},
                ],
            },
            {
                "seq": 3,
                "title": "开标一览表",
                "strategy": "template",
                "blocks": [
                    {"type": "text", "text": "（按招标文件格式填写：开标一览表）"},
                    {"type": "table", "rows": [["项目", "内容"], ["报价", "旧汇总表应被过滤"]]},
                ],
            },
            {
                "seq": 4,
                "title": "投标人类似项目业绩一览表",
                "strategy": "template",
                "blocks": [{"type": "table", "rows": [["项目", "内容"], ["业绩", "旧汇总表应被过滤"]]}],
            },
            {
                "seq": 5,
                "title": "人员配备与管理",
                "strategy": "template",
                "blocks": [{"type": "text", "text": "拟投入本项目的主要人员如下。"}],
            },
        ]
    }
    meta = {
        "project_name": "测试项目",
        "project_code": "ZB-2026-01",
        "tenderer": "示例招标人",
        "bidder": "示例环境科技有限公司",
        "quote": {"items": ["活动执行费 1200000"], "total": "1200000"},
        "materials": {
            "performances": [
                {"name": "类似项目一", "amount": "100 万元", "date": "2025-06-30", "proof": "合同关键页"}
            ],
            "personnel": [
                {"name": "张建国", "role": "项目经理", "cert_no": "CERT-001", "cert_expiry": "2028-12-31"}
            ],
        },
        "stamps": [{"id": "s1", "kind": "company_seal", "name": "公章", "path": str(stamp), "height_cm": 2.4}],
    }
    path = export_docx(gen, meta, tmp_path / "full.docx")
    doc = Document(str(path))
    texts = [p.text for p in doc.paragraphs]
    assert any("示例环境科技有限公司" in t for t in texts[:15])
    assert all("（按招标文件格式填写" not in t for t in texts)
    # 只有落款行带图，普通正文不带图
    stamp_paras = [p.text for p in doc.paragraphs if p._p.xpath(".//w:drawing")]
    assert stamp_paras == ["投标人（盖章）：示例环境科技有限公司 "]
    # 报价表、业绩表、人员表是真实数据表，而不是旧“项目 | 内容”汇总表
    headers = [[c.text.strip() for c in t.rows[0].cells] for t in doc.tables]
    assert ["序号", "报价项", "金额"] in headers
    assert ["序号", "项目名称", "合同金额", "完成时间", "证明材料"] in headers
    assert ["序号", "姓名", "拟任岗位", "证书编号", "证书有效期"] in headers
    assert ["项目", "内容"] not in headers
    assert all("旧汇总表" not in c.text for t in doc.tables for r in t.rows for c in r.cells)

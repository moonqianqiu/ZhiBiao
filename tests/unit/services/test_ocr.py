"""扫描件 OCR：检测、调用（全 mock 不联网）、清洗、缓存合并与三个入口的写回。"""

from __future__ import annotations

import threading
import shutil
import time
from pathlib import Path
from uuid import uuid4

import pymupdf
import pytest
from sqlalchemy import select

from app.config import Settings, get_settings
from app.core.db import SessionLocal
from app.core.models import (
    DocumentPage,
    DocumentSection,
    KnowledgeChunk,
    KnowledgeDocument,
    Page,
    Tender,
    TenderDocument,
)
from app.llm.vision import VisionUnavailable
from app.parsing import parse_tender
from app.services import documents, knowledge, ocr, pipeline
from app.services import tenders as tenders_admin


def _scan_png() -> bytes:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 8, 8), False)
    pix.clear_with(255)
    return pix.tobytes("png")


def _pdf(
    path: Path,
    pages: list[list[str] | None],
    *,
    image_pages: set[int] | None = None,
) -> Path:
    """pages 里 None 表示整页扫描图（无文本层、有整页图片）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    scan_png = _scan_png()
    doc = pymupdf.open()
    for idx, lines in enumerate(pages, start=1):
        page = doc.new_page()
        if lines is None or (image_pages and idx in image_pages):
            page.insert_image(page.rect, stream=scan_png)
        y = 72
        for line in lines or []:
            page.insert_text((72, y), line, fontname="china-s", fontsize=12)
            y += 22
    doc.save(str(path))
    doc.close()
    return path


def _cfg(**kwargs) -> Settings:
    base = {
        "ai_api_key": "sk-test",
        "ai_base_url": "https://api.siliconflow.cn/v1",
        "ai_allow_text_egress": True,
        "ocr_model": "PaddlePaddle/PaddleOCR-VL-1.5",
        "ocr_max_pages": 40,
        "ocr_concurrency": 1,
    }
    return Settings(**{**base, **kwargs})


class FakeOCRClient:
    """假客户端：记录收到的 prompt 与图片，按页码顺序返回（或抛错）。"""

    def __init__(self, cfg=None, script: dict[int, object] | None = None) -> None:
        self.cfg = cfg
        self.script = script or {}
        self.calls: list[tuple[str, bytes]] = []

    @property
    def available(self) -> bool:
        return True

    def read_page(self, png: bytes, prompt: str = ""):
        self.calls.append((prompt, png))
        index = len(self.calls)
        action = self.script.get(index, f"第 {index} 页文字")
        if isinstance(action, Exception):
            raise action

        class Result:
            text = action

        return Result()


# ---- 纯函数 -----------------------------------------------------------------


def test_clean_ocr_text_strips_internal_tokens() -> None:
    raw = "<|LOC_12|>投标截止时间：2026年12月25日  09:30\n\n<|LOC_40|>  项目编号：ZB-001 <|LOC_9|>"
    assert ocr.clean_ocr_text(raw) == "投标截止时间：2026年12月25日 09:30\n项目编号：ZB-001"


def test_scanned_pages_threshold_and_pending() -> None:
    cfg = _cfg(ocr_page_min_chars=20)
    pairs = [
        (1, "字" * 20),
        (2, "字" * 5),
        (3, ""),
        (4, "字" * 25),
        (5, "10 技术方案（格式自拟）"),
    ]
    image_pages = {2, 3, 5}
    assert ocr.scanned_pages_in_texts(pairs, cfg, image_pages=image_pages) == [2, 3]
    assert ocr.is_thin_text("10 技术方案（格式自拟）", cfg) is False
    assert ocr.is_scanned_page("", cfg, has_image=True) is True
    assert ocr.is_scanned_page("", cfg, has_image=False) is False
    assert ocr.scanned_pages_in_texts([(1, "  "), (2, "短"), (3, "字" * 30)], cfg, image_pages={1, 2}) == [1, 2]
    # 已成功 / 明确识别为空的页不再提示；失败页不在 meta 里，允许重试
    meta = {"pages": [2], "empty": [3], "failed": [{"page": 4, "error": "timeout"}]}
    assert ocr.pending_scanned([2, 3, 4, 5], meta) == [4, 5]
    assert ocr.processed_pages(None) == set()


def test_merge_summary_keeps_pages_from_previous_rounds() -> None:
    prev = {"pages": [1, 2], "empty": [3], "skipped": 5, "model": "old"}
    new = {"pages": [2, 4], "empty": [5], "skipped": 0, "model": "new"}
    merged = ocr.merge_summary(prev, new)
    assert merged["pages"] == [1, 2, 4]
    assert merged["empty"] == [3, 5] and merged["skipped"] == 0 and merged["model"] == "new"
    assert ocr.pending_scanned([1, 2, 3, 4, 5], merged) == [], "多轮 OCR 后已识别为空的页不能再变回待识别"


def test_cache_merge_accumulates_and_ignores_blank(tmp_path) -> None:
    cache = tmp_path / "t.ocr.json"
    assert ocr.load_cache(cache) == {}
    ocr.merge_cache(cache, {1: "第一页", 2: "   "}, model="m1")
    merged = ocr.merge_cache(cache, {3: "第三页", 1: "第一页-新"}, model="m2")
    assert merged == {1: "第一页-新", 3: "第三页"}
    assert ocr.load_cache(cache) == {1: "第一页-新", 3: "第三页"}
    ocr.clear_cache(cache)
    assert not cache.exists()


def test_available_reasons(tmp_path) -> None:
    ok, reason = ocr.available(_cfg())
    assert ok is True and reason == ""
    ok, reason = ocr.available(_cfg(ai_api_key=""))
    assert ok is False and "AI_API_KEY" in reason
    ok, reason = ocr.available(_cfg(ai_allow_text_egress=False))
    assert ok is False and "数据出境" in reason
    assert ocr.egress_host(_cfg()) == "api.siliconflow.cn"


# ---- recognize：全 mock，不联网 ----------------------------------------------


def test_recognize_only_uses_ocr_prompt_and_survives_failures(tmp_path, monkeypatch) -> None:
    pdf = _pdf(tmp_path / "scan.pdf", [None, None, None])
    fake = FakeOCRClient(
        script={
            1: "<|LOC_1|>第一页识别文字",
            2: VisionUnavailable("boom"),
            3: "   ",
        }
    )
    monkeypatch.setattr(ocr, "OCRClient", lambda cfg=None: fake)
    seen: list[tuple[int, int, int]] = []
    outcome = ocr.recognize(pdf, [1, 2, 3], _cfg(), on_progress=lambda d, t, p: seen.append((d, t, p)))

    assert all(prompt == ocr.OCR_PROMPT == "OCR:" for prompt, _ in fake.calls)
    assert all(png.startswith(b"\x89PNG") for _, png in fake.calls)
    assert seen == [(1, 3, 1), (2, 3, 2), (3, 3, 3)]
    assert outcome.texts == {1: "第一页识别文字"}
    assert outcome.ok_pages == [1]
    assert outcome.empty_pages == [3], "识别为空的页单独记，不反复重试"
    assert outcome.failed and outcome.failed[0]["page"] == 2 and "boom" in outcome.failed[0]["error"]
    summary = outcome.summary(targets=[1, 2, 3], skipped=2, max_pages=40, dpi=160)
    assert summary["pages"] == [1] and summary["empty"] == [3] and summary["skipped"] == 2 and summary["targets"] == 3


def test_recognize_runs_in_parallel_and_keeps_page_order(tmp_path, monkeypatch) -> None:
    pdf = _pdf(tmp_path / "scan.pdf", [None, None, None])
    lock = threading.Lock()
    active = {"now": 0, "max": 0}

    class SlowClient:
        def __init__(self, cfg=None) -> None:
            pass

        @property
        def available(self) -> bool:
            return True

        def read_page(self, png: bytes, prompt: str = ""):
            with lock:
                active["now"] += 1
                active["max"] = max(active["max"], active["now"])
            time.sleep(0.05)
            with lock:
                active["now"] -= 1

            class Result:
                text = "并行识别出来的文字"

            return Result()

    monkeypatch.setattr(ocr, "OCRClient", lambda cfg=None: SlowClient())
    outcome = ocr.recognize(pdf, [3, 1, 2], _cfg(ocr_concurrency=3))
    assert outcome.ok_pages == [3, 1, 2], "结果按传入的页码顺序返回，不受完成先后影响"
    assert active["max"] >= 2, "并发配置生效，不是一页一页串行"


def test_recognize_refuses_without_permission(tmp_path, monkeypatch) -> None:
    pdf = _pdf(tmp_path / "scan.pdf", [None])

    def boom(cfg=None):
        raise AssertionError("闸门没开时不应该创建客户端")

    monkeypatch.setattr(ocr, "OCRClient", boom)
    with pytest.raises(ocr.OcrUnavailable):
        ocr.recognize(pdf, [1], _cfg(ai_allow_text_egress=False))
    with pytest.raises(ocr.OcrUnavailable):
        ocr.recognize(pdf, [1], _cfg(ai_api_key=""))


def test_pdf_page_texts_and_scanned_detection(tmp_path) -> None:
    cfg = _cfg(ocr_page_min_chars=20)
    pdf = _pdf(
        tmp_path / "mix.pdf",
        [
            ["第一页有足够的正文内容用于抽取台账", "第二行也是正常正文"],
            None,
            ["只有几个字"],
        ],
    )
    texts = ocr.pdf_page_texts(pdf)
    assert len(texts) == 3
    assert ocr.scanned_pages_in_pdf(pdf, cfg) == [2], "短标题页没有大幅图片，不算扫描页"


def test_scanned_detection_ignores_blank_and_divider_pages(tmp_path) -> None:
    """空白页、卷首页、只有「附件：」的标题页即使没有文本，也不算扫描页。"""
    cfg = _cfg(ocr_page_min_chars=20)
    pdf = _pdf(
        tmp_path / "real-mix.pdf",
        [
            ["公开公平公正诚信", "11"],
            ["附件："],
            [],
            ["第一卷"],
            ["公开公平公正诚信", "68"],
        ],
        image_pages={1},
    )
    # 模拟入库清洗：去掉页眉页脚后，第 1 页和第 5 页正文为空；只有这两页有整页图片
    texts = [(1, ""), (2, "附件："), (3, ""), (4, "第一卷"), (5, "")]
    assert ocr.scanned_pages_in_pdf(pdf, cfg, texts=texts) == [1]


def test_page_image_ratio_respects_coverage_threshold(tmp_path) -> None:
    scan_png = _scan_png()
    doc = pymupdf.open()
    page = doc.new_page()
    assert ocr.page_has_scan_image(page) is False
    page.insert_image(page.rect, stream=scan_png)
    assert ocr.page_has_scan_image(page) is True
    assert ocr.page_image_ratio(page) == pytest.approx(1.0)
    # 小图标只占页面一小角，不应当作扫描页图片
    doc2 = pymupdf.open()
    page2 = doc2.new_page()
    page2.insert_image(pymupdf.Rect(0, 0, 50, 50), stream=scan_png)
    assert ocr.page_image_ratio(page2) < ocr.SCAN_IMAGE_MIN_RATIO
    assert ocr.page_has_scan_image(page2) is False
    doc.close()
    doc2.close()


def test_page_image_ratio_counts_overlapping_images_once() -> None:
    """两个各自约 14%、但重叠约 10% 的图片：直接相加会超过 20% 误判为扫描页。"""
    scan_png = _scan_png()
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_image(pymupdf.Rect(60, 100, 340, 350), stream=scan_png)
    page.insert_image(pymupdf.Rect(100, 140, 380, 390), stream=scan_png)
    ratio = ocr.page_image_ratio(page)
    assert ratio < ocr.SCAN_IMAGE_MIN_RATIO
    assert ocr.page_has_scan_image(page) is False
    doc.close()


# ---- parse 合并 -----------------------------------------------------------------


def test_parse_tender_merges_ocr_text_only_into_thin_pages(tmp_path) -> None:
    cfg = _cfg(ocr_page_min_chars=20)
    pdf = _pdf(
        tmp_path / "mix.pdf",
        [["第一页本来就有文本层，不能被 OCR 覆盖"], None],
    )
    plain = parse_tender(pdf, cfg, with_tables=False)
    assert plain.pages[1].text == ""
    assert "第二页 OCR 识别出来的正文内容，足够超过二十个字" not in plain.pages[0].text

    merged = parse_tender(
        pdf,
        cfg,
        with_tables=False,
        ocr_text={1: "不该覆盖原文", 2: "第二页 OCR 识别出来的正文内容，足够超过二十个字"},
    )
    assert merged.pages[0].text.startswith("第一页本来就有文本层")
    assert merged.pages[1].text == "第二页 OCR 识别出来的正文内容，足够超过二十个字"
    assert "ocr_filled=1" in merged.warnings


# ---- 主招标文件 OCR 任务（run_ocr，重跑 full 用桩替换） -----------------------


def test_pipeline_run_full_skips_llm_for_pure_scanned_without_ocr(tmp_path, monkeypatch) -> None:
    pdf = _pdf(tmp_path / "pure-scan.pdf", [None, None])
    cfg = _cfg(upload_dir=tmp_path / "uploads")
    with SessionLocal() as session, session.begin():
        row = Tender(filename=f"纯扫描件_{uuid4().hex[:8]}.pdf", status="uploaded", meta={"pdf_path": str(pdf)})
        session.add(row)
        session.flush()
        tender_id = row.id

    class FakeLLM:
        def __init__(self, settings, on_usage=None) -> None:
            self.available = True
            self.stage = ""

    def boom(*args, **kwargs):
        raise AssertionError("纯扫描件没有文本层，不该跑抽取让模型凭空编")

    monkeypatch.setattr(pipeline, "LLMClient", FakeLLM)
    monkeypatch.setattr(pipeline, "extract_all", boom)
    msgs: list[tuple[int, str]] = []
    try:
        pipeline.run_full(tender_id, pdf, cfg, lambda p, m: msgs.append((p, m)))
        with SessionLocal() as session:
            tender = session.get(Tender, tender_id)
            assert tender is not None and tender.status == "parsed" and tender.page_count == 2
        assert any("扫描件" in m for _, m in msgs)
        assert msgs[-1][0] == 100
    finally:
        shutil.rmtree(pipeline.artifacts_dir(tender_id), ignore_errors=True)
        tenders_admin.purge_tender(tender_id)


def test_pipeline_run_ocr_truncates_and_triggers_full_rerun(tmp_path, monkeypatch) -> None:
    pdf = _pdf(tmp_path / "scan.pdf", [None, None, None])
    cfg = _cfg(upload_dir=tmp_path / "uploads", ocr_max_pages=2)
    with SessionLocal() as session, session.begin():
        row = Tender(filename=f"OCR任务_{uuid4().hex[:8]}.pdf", status="parsed", meta={"pdf_path": str(pdf)})
        session.add(row)
        session.flush()
        tender_id = row.id
    calls: list[object] = []

    def fake_recognize(pdf_path, page_nos, settings, on_progress=None):
        calls.append(list(page_nos))
        pages = [ocr.PageOcr(page_no=no, text=f"第 {no} 页 OCR 正文内容，长度足够二十字以上", status="ok") for no in page_nos]
        return ocr.OcrOutcome(pages=pages, model=settings.ocr_model, elapsed_ms=12)

    def fake_run_full(tid, pdf_path, settings, report=None):
        calls.append(("full", tid))

    monkeypatch.setattr(ocr, "recognize", fake_recognize)
    monkeypatch.setattr(pipeline, "run_full", fake_run_full)
    try:
        with pytest.raises(ocr.OcrError):
            pipeline.run_ocr(tender_id, pdf, cfg, allow_ai_egress=False)
        assert calls == []

        summary = pipeline.run_ocr(tender_id, pdf, cfg, lambda p, m: None, allow_ai_egress=True)
        assert calls[0] == [1, 2], "单次最多送 max_pages 页"
        assert calls[1] == ("full", tender_id), "OCR 完成要自动整本重跑"
        assert summary["skipped"] == 1 and summary["pages"] == [1, 2]
        cache = ocr.load_cache(ocr.tender_cache_path(tender_id, cfg))
        assert sorted(cache) == [1, 2]
        with SessionLocal() as session:
            tender = session.get(Tender, tender_id)
            assert tender is not None
            assert tender.meta["ocr"]["skipped"] == 1
            assert tender.meta["ocr"]["pages"] == [1, 2]
    finally:
        with SessionLocal() as session, session.begin():
            row = session.get(Tender, tender_id)
            if row is not None:
                session.execute(Page.__table__.delete().where(Page.tender_id == tender_id))
                session.delete(row)
        ocr.clear_cache(ocr.tender_cache_path(tender_id, cfg))


def test_pipeline_run_ocr_uses_stored_pages_when_pdf_has_header_only_scan(tmp_path, monkeypatch) -> None:
    """扫描页在原始 PDF 文本层里只剩页眉页脚（「公开公平公正诚信」+页码，8 个汉字），
    入库文本去掉页眉页脚后为空。OCR 要按入库文本判定扫描页，不能一启动就报“没有需要 OCR 的扫描页”。"""
    pdf = _pdf(
        tmp_path / "scan-header.pdf",
        [["公开公平公正诚信", "1"], ["公开公平公正诚信", "2"], ["公开公平公正诚信", "3"]],
        image_pages={1, 2, 3},
    )
    cfg = _cfg(upload_dir=tmp_path / "uploads")
    with SessionLocal() as session, session.begin():
        row = Tender(filename=f"带页眉扫描_{uuid4().hex[:8]}.pdf", status="parsed", meta={"pdf_path": str(pdf)})
        session.add(row)
        session.flush()
        tender_id = row.id
        session.add_all([Page(tender_id=tender_id, page_no=no, text="") for no in (1, 2, 3)])

    calls: list[object] = []

    def fake_recognize(pdf_path, page_nos, settings, on_progress=None):
        calls.append(list(page_nos))
        pages = [
            ocr.PageOcr(page_no=no, text=f"第 {no} 页 OCR 正文内容，长度足够二十字以上", status="ok")
            for no in page_nos
        ]
        return ocr.OcrOutcome(pages=pages, model=settings.ocr_model, elapsed_ms=12)

    def fake_run_full(tid, pdf_path, settings, report=None):
        calls.append(("full", tid))

    monkeypatch.setattr(ocr, "recognize", fake_recognize)
    monkeypatch.setattr(pipeline, "run_full", fake_run_full)
    try:
        summary = pipeline.run_ocr(tender_id, pdf, cfg, lambda p, m: None, allow_ai_egress=True)
        assert calls[0] == [1, 2, 3], "只剩页眉页脚文字的扫描页也要进 OCR"
        assert summary["pages"] == [1, 2, 3]
        assert calls[1] == ("full", tender_id)
    finally:
        with SessionLocal() as session, session.begin():
            row = session.get(Tender, tender_id)
            if row is not None:
                session.execute(Page.__table__.delete().where(Page.tender_id == tender_id))
                session.delete(row)
        ocr.clear_cache(ocr.tender_cache_path(tender_id, cfg))


# ---- 澄清答疑附件 ---------------------------------------------------------------


def test_document_ocr_writes_back_pages_and_chars(tmp_path, monkeypatch) -> None:
    cfg = get_settings().model_copy(
        update={
            "upload_dir": tmp_path / "uploads",
            "ai_api_key": "sk-test",
            "ai_allow_text_egress": True,
            "ocr_model": "test-ocr",
        }
    )
    pdf = _pdf(tmp_path / "src.pdf", [None])
    with SessionLocal() as session, session.begin():
        tender = Tender(filename=f"附件OCR_{uuid4().hex[:8]}.pdf", status="parsed", meta={})
        session.add(tender)
        session.flush()
        tender_id = tender.id
        doc = documents.add_document(
            session, tender, filename="扫描澄清.pdf", data=pdf.read_bytes(), doc_type="clarification", cfg=cfg
        )
        doc_id = doc.id
        assert doc.text_chars == 0
        assert documents.scanned_page_nos(session, doc_id, cfg) == [1]

    def fake_recognize(pdf_path, page_nos, settings, on_progress=None):
        pages = [
            ocr.PageOcr(page_no=no, text="投标截止时间：2026年12月25日 09:30", status="ok")
            for no in page_nos
        ]
        return ocr.OcrOutcome(pages=pages, model=settings.ocr_model, elapsed_ms=5)

    monkeypatch.setattr(ocr, "recognize", fake_recognize)
    try:
        with SessionLocal() as session, session.begin():
            doc = session.get(TenderDocument, doc_id)
            with pytest.raises(documents.DocumentError):
                documents.ocr_document(session, doc, cfg=cfg, allow_ai_egress=False)
        with SessionLocal() as session, session.begin():
            doc = session.get(TenderDocument, doc_id)
            summary = documents.ocr_document(session, doc, cfg=cfg, allow_ai_egress=True)
            assert summary["pages"] == [1]
            doc_id = doc.id
        with SessionLocal() as session:
            doc = session.get(TenderDocument, doc_id)
            assert doc is not None
            assert "2026年12月25日" in documents.document_page_text(session, doc_id, 1)
            assert doc.text_chars == len("投标截止时间：2026年12月25日 09:30")
            assert doc.meta["ocr"]["pages"] == [1] and doc.meta["scanned"] is False
            assert documents.scanned_page_nos(session, doc_id, cfg) == []
            # 已经识别过的页不会再被当成扫描页
            with pytest.raises(documents.DocumentError):
                documents.ocr_document(session, session.get(TenderDocument, doc_id), cfg=cfg, allow_ai_egress=True)
        with SessionLocal() as session, session.begin():
            doc = session.get(TenderDocument, doc_id)
            assert doc is not None
            documents.delete_document(session, doc, cfg=cfg)
    finally:
        with SessionLocal() as session, session.begin():
            row = session.get(Tender, tender_id)
            if row is not None:
                for d in session.scalars(select(TenderDocument).where(TenderDocument.tender_id == tender_id)).all():
                    session.execute(DocumentPage.__table__.delete().where(DocumentPage.document_id == d.id))
                    session.execute(DocumentSection.__table__.delete().where(DocumentSection.document_id == d.id))
                    session.delete(d)
                session.delete(row)


# ---- 企业素材库 -----------------------------------------------------------------


def test_knowledge_scanned_pdf_placeholder_then_ocr(tmp_path, monkeypatch) -> None:
    cfg = get_settings().model_copy(
        update={
            "knowledge_dir": tmp_path / "knowledge",
            "ai_api_key": "sk-test",
            "ai_allow_text_egress": True,
            "ocr_model": "test-ocr",
        }
    )
    pdf = _pdf(tmp_path / "scan.pdf", [None])
    doc_id = None
    try:
        with SessionLocal() as session, session.begin():
            doc = knowledge.save_document(
                session,
                "扫描版资质证书.pdf",
                pdf.read_bytes(),
                title=f"扫描素材_{uuid4().hex[:6]}",
                doc_type="qualification",
                cfg=cfg,
            )
            doc_id = doc.id
            assert doc.chunk_count == 0 and doc.char_count == 0
            assert doc.meta["scanned"] is True and doc.meta["scanned_pages"] == [1]

        def fake_recognize(pdf_path, page_nos, settings, on_progress=None):
            pages = [
                ocr.PageOcr(page_no=no, text="安全生产许可证 证书编号 A123，有效期至 2027-12-31", status="ok")
                for no in page_nos
            ]
            return ocr.OcrOutcome(pages=pages, model=settings.ocr_model, elapsed_ms=5)

        monkeypatch.setattr(ocr, "recognize", fake_recognize)
        with SessionLocal() as session, session.begin():
            summary = knowledge.ocr_document(session, doc_id, cfg=cfg, allow_ai_egress=True)
            assert summary["pages"] == [1]
        with SessionLocal() as session:
            doc = session.get(KnowledgeDocument, doc_id)
            assert doc is not None
            assert doc.chunk_count >= 1 and doc.char_count > 0
            assert doc.meta["scanned"] is False and doc.meta["scanned_pages"] == []
            assert doc.meta["ocr"]["pages"] == [1]
            hit = knowledge.search(session, "安全生产许可证", top_k=3, cfg=cfg)
            assert any("安全生产许可证" in item["text"] for item in hit["items"])
            with pytest.raises(knowledge.KnowledgeError):
                knowledge.ocr_document(session, doc_id, cfg=cfg, allow_ai_egress=True)
        with SessionLocal() as session, session.begin():
            doc = session.get(KnowledgeDocument, doc_id)
            file_path = Path(doc.file_path)
            knowledge.delete_document(session, doc_id)
        assert not Path(str(file_path) + ".ocr.json").exists(), "删除素材要连 OCR 缓存一起清掉"
        doc_id = None
    finally:
        if doc_id is not None:
            with SessionLocal() as session, session.begin():
                doc = session.get(KnowledgeDocument, doc_id)
                if doc is not None:
                    session.execute(KnowledgeChunk.__table__.delete().where(KnowledgeChunk.document_id == doc_id))
                    session.delete(doc)
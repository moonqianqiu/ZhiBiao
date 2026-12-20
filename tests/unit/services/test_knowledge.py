"""企业知识库：入库切块、去重、启停、关键词检索与生成引用。"""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.core.db import SessionLocal
from app.core.models import KnowledgeChunk, KnowledgeDocument
from app.services import knowledge

SAMPLE = """# 智慧校园整体技术方案
## 系统架构
本方案采用微服务架构，建设统一数据中台，支持教学、教务、后勤等多业务系统对接，提供统一身份认证与数据治理能力。

## 实施计划
项目分为需求调研、系统设计、开发实施、试运行和验收五个阶段，每个阶段输出对应的交付文档并组织评审。

## 售后服务
提供 7×24 小时热线支持，一般故障 2 小时内响应，重大故障 4 小时内到达现场，质保期内免费升级。
"""


def _cleanup(doc_id=None) -> None:
    with SessionLocal() as session, session.begin():
        if doc_id is not None:
            doc = session.get(KnowledgeDocument, doc_id)
            if doc is not None:
                path = doc.file_path
                session.execute(
                    KnowledgeChunk.__table__.delete().where(KnowledgeChunk.document_id == doc_id)
                )
                session.delete(doc)
                if path:
                    from pathlib import Path

                    p = Path(path)
                    if p.exists():
                        p.unlink()


@pytest.fixture()
def cfg(tmp_path):
    return get_settings().model_copy(update={"knowledge_dir": tmp_path / "knowledge"})


def test_save_chunk_search_and_disable(cfg) -> None:
    title = f"测试素材_{uuid4().hex[:8]}"
    with SessionLocal() as session, session.begin():
        doc = knowledge.save_document(
            session,
            "智慧校园方案.md",
            SAMPLE.encode("utf-8"),
            title=title,
            doc_type="technical_plan",
            tags="智慧校园, 技术方案",
            expiry_date="2027-12-31",
            cfg=cfg,
        )
        doc_id = doc.id
    try:
        with SessionLocal() as session:
            doc = session.get(KnowledgeDocument, doc_id)
            assert doc is not None
            assert doc.chunk_count >= 1
            assert doc.char_count > 0
            assert doc.tags == ["智慧校园", "技术方案"]
            assert knowledge.doc_type_label(doc.doc_type) == "技术方案"
            chunks = knowledge.get_chunks(session, doc_id)
            assert chunks and chunks[0].char_count > 0
            # 文件确实落到临时目录
            assert (cfg.knowledge_dir).exists()

        with SessionLocal() as session:
            with pytest.raises(knowledge.KnowledgeExists):
                knowledge.save_document(
                    session,
                    "重复.md",
                    SAMPLE.encode("utf-8"),
                    title="重复标题",
                    doc_type="technical_plan",
                    cfg=cfg,
                )

        with SessionLocal() as session:
            result = knowledge.search(session, "微服务 数据中台", top_k=5, cfg=cfg)
            assert result["mode"] == "keyword"
            assert result["semantic_used"] is False
            titles = [item["document_title"] for item in result["items"]]
            assert title in titles
            hit = next(item for item in result["items"] if item["document_title"] == title)
            assert "系统架构" in hit["heading"] or "微服务" in hit["text"]

        with SessionLocal() as session, session.begin():
            knowledge.update_document(session, doc_id, enabled=False)
        with SessionLocal() as session:
            result = knowledge.search(session, "微服务 数据中台", top_k=5, cfg=cfg)
            assert title not in [item["document_title"] for item in result["items"]]

        with SessionLocal() as session, session.begin():
            knowledge.update_document(session, doc_id, enabled=True, title=title + "（更新）")
        with SessionLocal() as session:
            ctx, citations = knowledge.search_for_generation(
                session, knowledge.build_query("系统架构", ["技术方案完整性"]), top_k=3, cfg=cfg
            )
            assert title + "（更新）" in ctx
            assert citations
            cit = next(c for c in citations if c["title"] == title + "（更新）")
            assert cit["chunk_id"] and cit["document_id"]
            assert isinstance(cit["document_id"], str)
    finally:
        _cleanup(doc_id)


def test_generation_search_excludes_demo_material(cfg) -> None:
    title = f"历史样例演示_{uuid4().hex[:8]}"
    with SessionLocal() as session, session.begin():
        doc = knowledge.save_document(
            session,
            "演示样例.txt",
            "星云专属演示方案：采用微服务架构建设统一数据中台。".encode("utf-8"),
            title=title,
            doc_type="technical_plan",
            cfg=cfg,
        )
        doc_id = doc.id
    try:
        with SessionLocal() as session:
            normal = knowledge.search(session, "星云专属演示方案", top_k=5, cfg=cfg)
            assert title in [item["document_title"] for item in normal["items"]]
            ctx, _citations = knowledge.search_for_generation(
                session, "星云专属演示方案", top_k=5, cfg=cfg
            )
            assert title not in ctx
    finally:
        _cleanup(doc_id)


def test_expired_document_is_excluded_from_search_and_generation(cfg) -> None:
    title = f"过期资质_{uuid4().hex[:8]}"
    marker = f"过期演示词{uuid4().hex[:8]}"
    with SessionLocal() as session, session.begin():
        doc = knowledge.save_document(
            session,
            "过期资质.txt",
            f"{marker}：本文件证明企业具备某项已到期资质。".encode("utf-8"),
            title=title,
            doc_type="qualification",
            expiry_date="2020-01-01",
            cfg=cfg,
        )
        doc_id = doc.id
    try:
        with SessionLocal() as session:
            result = knowledge.search(session, marker, top_k=5, cfg=cfg)
            assert title not in [item["document_title"] for item in result["items"]]
            ctx, _citations = knowledge.search_for_generation(session, marker, top_k=5, cfg=cfg)
            assert title not in ctx
    finally:
        _cleanup(doc_id)


def test_reject_bad_documents_and_delete(cfg) -> None:
    with SessionLocal() as session, session.begin():
        with pytest.raises(knowledge.KnowledgeError):
            knowledge.save_document(session, "a.exe", b"MZ", cfg=cfg)

    with SessionLocal() as session, session.begin():
        with pytest.raises(knowledge.KnowledgeError):
            knowledge.save_document(session, "empty.txt", b"   \n\n", title="空文档", cfg=cfg)

    with SessionLocal() as session, session.begin():
        doc = knowledge.save_document(
            session,
            "售后手册.txt",
            "第一章 售后服务\n\n提供 7×24 小时热线支持，一般故障 2 小时内响应。".encode("utf-8"),
            title=f"售后_{uuid4().hex[:6]}",
            doc_type="after_sales",
            cfg=cfg,
        )
        doc_id = doc.id
        file_path = doc.file_path
    try:
        with SessionLocal() as session, session.begin():
            knowledge.delete_document(session, doc_id)
        with SessionLocal() as session:
            assert session.get(KnowledgeDocument, doc_id) is None
            assert (
                session.scalar(
                    select(KnowledgeChunk).where(KnowledgeChunk.document_id == doc_id)
                )
                is None
            )
        from pathlib import Path

        assert not Path(file_path).exists()
    finally:
        _cleanup(doc_id)
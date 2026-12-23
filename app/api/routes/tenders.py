"""招标文件相关端点：上传、列表、台账、章节、检查、导出。"""

from __future__ import annotations

from pathlib import Path
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_any_tender_or_404, get_tender_or_404
from app.api.schemas import (
    AnonymityIgnoreDuplicatesIn,
    AnonymityIgnoreIn,
    AnonymityModeIn,
    AssistFixProposalIn,
    FactOut,
    FactUpdateIn,
    FillImageOut,
    FillIn,
    FillOut,
    IssueOut,
    IssuesOut,
    IssueStats,
    JobOut,
    OcrIn,
    OcrInfoOut,
    OcrStatusOut,
    PlaceholderFillIn,
    PlaceholderOut,
    PlaceholdersOut,
    QuoteIn,
    QuoteOut,
    RecycleItem,
    RecycleOut,
    TechParamsIn,
    TechParamsOut,
    TechProductSelectionIn,
    RejectOut,
    RerunIn,
    RevisionOut,
    RewriteIn,
    RewriteOut,
    RunOut,
    RunsOut,
    RunSummary,
    ScoreOut,
    SectionOut,
    SectionUpdateIn,
    TenderCounts,
    TenderOut,
    TemplateSelectIn,
    UploadOut,
)
from app.agent import store as workflow_store
from app.config import get_settings
from app.export.template_store import (
    delete_template,
    get_library_template,
    resolve_project_template,
    save_template,
)
from app.core import repo
from app.extraction.dto import FACT_KEYS
from app.extraction.runner import MODULES
from app.core.db import get_session
from app.core.models import (
    Issue,
    Job,
    Page,
    RejectItem,
    RewriteSuggestion,
    Run,
    ScoreItem,
    Section,
    Tender,
    TenderFact,
    User,
)
from app.services import (
    anonymity,
    assist_fix,
    audit,
    bidder_checklist,
    bidder_profiles,
    auth as auth_service,
    checkreport,
    decision,
    fill,
    fill_images,
    jobs,
    matrix,
    ocr,
    pipeline,
    selfcheck,
    tech_params as tech_service,
    tenders as tender_admin,
    usage,
)
from app.services.placeholders import find_placeholders
from app.selfcheck.scanner import SelfCheckResult

router = APIRouter(prefix="/tenders", tags=["tenders"])

MAX_UPLOAD_BYTES = 120 * 1024 * 1024


def _count(session: Session, model, tender_id: UUID, *where) -> int:
    stmt = select(func.count()).select_from(model).where(model.tender_id == tender_id, *where)
    return int(session.scalar(stmt) or 0)


def _counts(session: Session, tender_id: UUID) -> TenderCounts:
    words = session.scalar(
        select(func.coalesce(func.sum(Section.word_count), 0)).where(Section.tender_id == tender_id)
    )
    return TenderCounts(
        pages=_count(session, Page, tender_id),
        facts=_count(session, TenderFact, tender_id),
        scores=_count(session, ScoreItem, tender_id),
        rejects=_count(session, RejectItem, tender_id),
        sections=_count(session, Section, tender_id),
        issues=_count(session, Issue, tender_id),
        must_fix=_count(session, Issue, tender_id, Issue.state == "must_fix"),
        words=int(words or 0),
    )


def _latest_job(session: Session, tender_id: UUID) -> Job | None:
    return session.scalar(
        select(Job).where(Job.tender_id == tender_id).order_by(Job.created_at.desc()).limit(1)
    )


def _tender_out(session: Session, tender: Tender) -> TenderOut:
    job = _latest_job(session, tender.id)
    owner = session.get(User, tender.owner_id) if tender.owner_id else None
    tpl = resolve_project_template(session, tender)
    profile_row = bidder_profiles.profile_for_tender(session, tender)
    return TenderOut(
        id=tender.id,
        filename=tender.filename,
        page_count=tender.page_count,
        status=tender.status,
        created_at=tender.created_at,
        owner_id=tender.owner_id,
        owner_name=(owner.display_name or owner.username) if owner else "",
        bidder_profile_id=profile_row.id if profile_row else tender.bidder_profile_id,
        bidder_profile_name=(profile_row.name or profile_row.company_name) if profile_row else "",
        counts=_counts(session, tender.id),
        can_export=bool((tender.meta or {}).get("can_export")),
        job=JobOut.model_validate(job) if job else None,
        last_export=(tender.meta or {}).get("last_export"),
        has_template=tpl["path"] is not None,
        template_selected=tpl["selected"],
        template_id=tpl["id"],
        template_name=tpl["name"],
        template_source=tpl["source"],
        template_reason=tpl["reason"],
        bid_mode=tpl["effective_bid_mode"],
        workflow=(tender.meta or {}).get("workflow"),
    )


_get_tender = get_tender_or_404
_get_any_tender = get_any_tender_or_404


@router.post("", response_model=UploadOut)
async def upload_tender(
    file: UploadFile = File(...),
    mode: str = Form("assist"),
    bidder_profile_id: int | None = Form(None),
    session: Session = Depends(get_session),
) -> UploadOut:
    mode = (mode or "assist").strip().lower()
    if mode not in ("auto", "assist"):
        raise HTTPException(status_code=400, detail="mode 只能是 auto（全 AI 自动写标）或 assist（AI 辅助写标）")
    actor = auth_service.current_actor()
    try:
        bind_profile = bidder_profiles.resolve_profile_for_bind(session, actor, bidder_profile_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    filename = file.filename or "未命名.pdf"
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="只支持 PDF")

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="文件为空")
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="文件超过 120MB")

    cfg = get_settings()
    cfg.ensure_dirs()

    # 同名文件视为同一项目：复用 tender，清掉旧产物后重新排队；回收站里的旧项目不复用
    tender = session.scalar(
        select(Tender)
        .where(Tender.filename == filename, Tender.deleted_at.is_(None))
        .order_by(Tender.created_at, Tender.id)
        .limit(1)
    )
    if tender is not None:
        if not auth_service.can_access_tender(auth_service.current_actor(), tender):
            raise HTTPException(
                status_code=403,
                detail={"code": "forbidden", "message": "同名项目属于其他账号，请重命名文件后再上传"},
            )
        active = session.scalar(
            select(Job).where(
                Job.tender_id == tender.id,
                Job.status.in_(("pending", "running")),
            )
        )
        if active is not None:
            raise HTTPException(status_code=409, detail="这份文件正在处理中，请等当前任务结束")

        path = cfg.upload_dir / f"{tender.id}.pdf"
        path.write_bytes(data)
        repo.reset_pipeline(session, tender.id)
        # 同名重跑必须清掉旧阶段产物，否则会复用旧 parse/extract/outline，大纲漏章且抽取值陈旧
        pipeline.clear_artifacts(tender.id)
        # 新文件重新来：旧的扫描页 OCR 结果作废，避免张冠李戴
        ocr.clear_cache(ocr.tender_cache_path(tender.id, cfg))
        tender.page_count = 0
        tender.status = "uploaded"
        tender.bidder_profile_id = bind_profile.id
        # 历史无归属项目被编辑重新上传后，归到当前账号，避免仍对所有编辑可见
        if tender.owner_id is None and actor and actor.id:
            tender.owner_id = actor.id
        meta = {
            k: v
            for k, v in (tender.meta or {}).items()
            if k
            not in (
                "can_export",
                "issue_stats",
                "export_check",
                "last_export",
                "tech_params",
                "tech_params_auto",
                "ai_review",
                "error",
                "ocr",
                "workflow",
            )
        }
        tender.meta = {**meta, "pdf_path": str(path), "size": len(data)}
    else:
        tender = Tender(
            id=uuid4(),
            filename=filename,
            status="uploaded",
            meta={},
            owner_id=actor.id if actor and actor.id else None,
            bidder_profile_id=bind_profile.id,
        )
        path = cfg.upload_dir / f"{tender.id}.pdf"
        path.write_bytes(data)
        tender.meta = {"pdf_path": str(path), "size": len(data)}
        session.add(tender)

    session.flush()
    workflow_run = None
    if mode == "auto":
        actor = auth_service.current_actor()
        workflow_run = workflow_store.create_run(
            session,
            tender.id,
            "full",
            actor.id if actor and actor.id else None,
            cfg,
        )
        workflow_store.add_event(
            session,
            workflow_run.id,
            "run_queued",
            "已创建全 AI 自动写标流程，等待开始",
            {"mode": "full"},
        )
        workflow_store.sync_meta(session, workflow_run)
        job = jobs.enqueue(session, tender.id, "workflow", {"run_id": str(workflow_run.id), "mode": "full"})
    else:
        job = jobs.enqueue(session, tender.id, "full")
    audit.record(
        session,
        "tender.upload",
        object_type="tender",
        object_id=tender.id,
        tender_id=tender.id,
        detail={"filename": filename, "size": len(data), "job_id": job.id, "mode": mode},
    )
    session.commit()

    return UploadOut(tender=_tender_out(session, tender), job=JobOut.model_validate(job))


@router.get("", response_model=list[TenderOut])
def list_tenders(session: Session = Depends(get_session)) -> list[TenderOut]:
    stmt = (
        select(Tender)
        .where(Tender.deleted_at.is_(None))
        .order_by(Tender.created_at.desc())
    )
    cond = auth_service.visible_tender_filter(auth_service.current_actor())
    if cond is not None:
        stmt = stmt.where(cond)
    tenders = session.scalars(stmt).all()
    return [_tender_out(session, t) for t in tenders]


@router.get("/recycle-bin", response_model=RecycleOut)
def list_recycle_bin(session: Session = Depends(get_session)) -> RecycleOut:
    """回收站：项目文件还在磁盘上，只是不再出现在项目列表里。"""
    stmt = (
        select(Tender)
        .where(Tender.deleted_at.is_not(None))
        .order_by(Tender.deleted_at.desc())
    )
    cond = auth_service.visible_tender_filter(auth_service.current_actor())
    if cond is not None:
        stmt = stmt.where(cond)
    tenders = session.scalars(stmt).all()
    items = [
        RecycleItem(
            id=t.id,
            filename=t.filename,
            page_count=t.page_count,
            deleted_at=t.deleted_at,
            size_bytes=tender_admin.tender_disk_bytes(t.id),
        )
        for t in tenders
    ]
    return RecycleOut(items=items, total_bytes=sum(i.size_bytes for i in items))


@router.post("/{tender_id}/extract/{module}", response_model=JobOut, status_code=202)
def rerun_extract_module(
    tender_id: UUID, module: str, session: Session = Depends(get_session)
) -> JobOut:
    _get_tender(session, tender_id)
    if module not in MODULES:
        raise HTTPException(status_code=400, detail=f"未知抽取模块：{module}")
    active = session.scalar(
        select(Job).where(
            Job.tender_id == tender_id,
            Job.status.in_(("pending", "running")),
        )
    )
    if active is not None:
        raise HTTPException(status_code=409, detail="有任务在跑，等它结束再重跑本段")

    job = jobs.enqueue(session, tender_id, "extract", {"module": module})
    audit.record(
        session,
        "tender.extract_rerun",
        object_type="tender",
        object_id=tender_id,
        tender_id=tender_id,
        detail={"module": module, "job_id": job.id},
    )
    session.commit()
    return JobOut.model_validate(job)


@router.get("/{tender_id}", response_model=TenderOut)
def get_tender(tender_id: UUID, session: Session = Depends(get_session)) -> TenderOut:
    return _tender_out(session, _get_tender(session, tender_id))


@router.get("/{tender_id}/ocr", response_model=OcrStatusOut)
def ocr_status(tender_id: UUID, session: Session = Depends(get_session)) -> OcrStatusOut:
    """扫描页状态：哪些页还没有文本层、OCR 能不能用、上一轮识别概要。"""
    tender = _get_tender(session, tender_id)
    cfg = get_settings()
    ok, reason = ocr.available(cfg)
    rows = session.execute(
        select(Page.page_no, Page.text).where(Page.tender_id == tender_id).order_by(Page.page_no)
    ).all()
    meta_ocr = (tender.meta or {}).get("ocr") or None
    pdf_path = tender_admin.pdf_path_for(tender, cfg)
    scanned = (
        ocr.scanned_pages_in_pdf(pdf_path, cfg, texts=[(no, text or "") for no, text in rows])
        if pdf_path is not None and pdf_path.is_file()
        else []
    )
    pending = ocr.pending_scanned(scanned, meta_ocr)
    return OcrStatusOut(
        available=ok,
        reason=reason,
        egress_host=ocr.egress_host(cfg),
        total_pages=tender.page_count or len(rows),
        scanned_pages=pending,
        max_pages=cfg.ocr_max_pages,
        model=cfg.ocr_model if ok else "",
        ocr=OcrInfoOut.model_validate(meta_ocr) if meta_ocr else None,
    )


@router.post("/{tender_id}/ocr", response_model=JobOut, status_code=202)
def start_ocr(
    tender_id: UUID, body: OcrIn, session: Session = Depends(get_session)
) -> JobOut:
    """对扫描页做 OCR：手动确认出境后才发请求，完成后自动整本重跑。"""
    tender = _get_tender(session, tender_id)
    cfg = get_settings()
    ok, reason = ocr.available(cfg)
    if not ok:
        raise HTTPException(
            status_code=409, detail={"code": "ocr_unavailable", "message": f"OCR 不可用：{reason}"}
        )
    if not body.allow_ai_egress:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "egress_not_allowed",
                "message": "OCR 会把扫描页图片发到第三方，需要显式确认后再发起",
            },
        )
    pdf_path = tender_admin.pdf_path_for(tender, cfg)
    if pdf_path is None or not pdf_path.is_file():
        raise HTTPException(status_code=409, detail="原始 PDF 已丢失，请重新上传")
    active = session.scalar(
        select(Job).where(Job.tender_id == tender_id, Job.status.in_(("pending", "running")))
    )
    if active is not None:
        raise HTTPException(status_code=409, detail="有任务在跑，等它结束再做 OCR")
    rows = session.execute(
        select(Page.page_no, Page.text).where(Page.tender_id == tender_id).order_by(Page.page_no)
    ).all()
    if not rows:
        raise HTTPException(status_code=409, detail="还没有解析出页面，等初次解析完成后再试")
    meta_ocr = (tender.meta or {}).get("ocr")
    pending = ocr.pending_scanned(
        ocr.scanned_pages_in_pdf(
            pdf_path,
            cfg,
            texts=[(no, text or "") for no, text in rows],
        ),
        meta_ocr,
    )
    if not pending:
        raise HTTPException(
            status_code=400,
            detail={"code": "no_scanned_pages", "message": "未检测到需要 OCR 的扫描页"},
        )
    limit = max(int(cfg.ocr_max_pages), 1)
    job = jobs.enqueue(session, tender_id, "ocr", {"allow_ai_egress": True})
    audit.record(
        session,
        "tender.ocr",
        object_type="tender",
        object_id=tender_id,
        tender_id=tender_id,
        detail={
            "pages": pending[:limit],
            "pending": len(pending),
            "max_pages": limit,
            "model": cfg.ocr_model,
            "allow_ai_egress": True,
            "job_id": job.id,
        },
    )
    session.commit()
    return JobOut.model_validate(job)


@router.post("/{tender_id}/rerun", response_model=JobOut)
def rerun(
    tender_id: UUID, body: RerunIn, session: Session = Depends(get_session)
) -> JobOut:
    tender = _get_tender(session, tender_id)
    if body.kind != "full":
        raise HTTPException(status_code=400, detail="v0.1 只支持整体重跑")
    pdf_path = tender_admin.pdf_path_for(tender, get_settings())
    if pdf_path is None or not pdf_path.is_file():
        raise HTTPException(status_code=409, detail="原始 PDF 已丢失，请重新上传")
    active = session.scalar(
        select(Job).where(
            Job.tender_id == tender.id,
            Job.status.in_(("pending", "running")),
        )
    )
    if active is not None:
        raise HTTPException(status_code=409, detail="已有任务在跑，等它结束再重跑")
    job = jobs.enqueue(session, tender.id, "full")
    audit.record(
        session,
        "tender.rerun",
        object_type="tender",
        object_id=tender.id,
        tender_id=tender.id,
        detail={"filename": tender.filename, "job_id": job.id},
    )
    session.commit()
    return JobOut.model_validate(job)


@router.get("/{tender_id}/facts", response_model=list[FactOut])
def list_facts(tender_id: UUID, session: Session = Depends(get_session)) -> list[FactOut]:
    _get_tender(session, tender_id)
    rows = session.scalars(
        select(TenderFact).where(TenderFact.tender_id == tender_id).order_by(TenderFact.id)
    ).all()
    return [FactOut.model_validate(r) for r in rows]


@router.put("/{tender_id}/facts/{fact_key}", response_model=FactOut)
def update_fact(
    tender_id: UUID,
    fact_key: str,
    body: FactUpdateIn,
    session: Session = Depends(get_session),
) -> FactOut:
    """人工修改或补充台账事实（如投标截止时间），保存后立即用于倒计时与后续检查/写作。"""
    tender = _get_tender(session, tender_id)
    if fact_key not in FACT_KEYS:
        raise HTTPException(status_code=400, detail="不支持的台账字段")
    active = session.scalar(
        select(Job).where(
            Job.tender_id == tender_id, Job.status.in_(("pending", "running"))
        )
    )
    if active is not None:
        raise HTTPException(status_code=409, detail="有任务在跑，等它结束再改台账")
    if body.page is not None and not (1 <= body.page <= int(tender.page_count or 0)):
        raise HTTPException(status_code=400, detail="页码超出招标文件页数范围")

    row = session.scalar(
        select(TenderFact).where(
            TenderFact.tender_id == tender_id, TenderFact.fact_key == fact_key
        )
    )
    before = row.value if row is not None else None
    created = row is None
    if row is None:
        row = TenderFact(tender_id=tender_id, fact_key=fact_key)
        session.add(row)
    row.value = body.value.strip()
    row.unit = (body.unit or "").strip() or None
    row.page = body.page
    if body.source_quote is not None:
        row.source_quote = body.source_quote.strip() or None
    elif created:
        row.source_quote = None
    row.state = "ok"
    session.commit()
    session.refresh(row)
    audit.log_action(
        "fact.update",
        object_type="tender_fact",
        object_id=f"{tender_id}:{fact_key}",
        tender_id=tender_id,
        detail={
            "fact_key": fact_key,
            "before": before,
            "value": row.value,
            "page": row.page,
            "created": created,
        },
    )
    return FactOut.model_validate(row)


@router.get("/{tender_id}/scores", response_model=list[ScoreOut])
def list_scores(tender_id: UUID, session: Session = Depends(get_session)) -> list[ScoreOut]:
    _get_tender(session, tender_id)
    rows = session.scalars(
        select(ScoreItem).where(ScoreItem.tender_id == tender_id).order_by(ScoreItem.seq)
    ).all()
    return [ScoreOut.model_validate(r) for r in rows]


@router.get("/{tender_id}/rejects", response_model=list[RejectOut])
def list_rejects(tender_id: UUID, session: Session = Depends(get_session)) -> list[RejectOut]:
    _get_tender(session, tender_id)
    rows = session.scalars(
        select(RejectItem).where(RejectItem.tender_id == tender_id).order_by(RejectItem.id)
    ).all()
    return [RejectOut.model_validate(r) for r in rows]


@router.get("/{tender_id}/sections", response_model=list[SectionOut])
def list_sections(tender_id: UUID, session: Session = Depends(get_session)) -> list[SectionOut]:
    _get_tender(session, tender_id)
    rows = session.scalars(
        select(Section).where(Section.tender_id == tender_id).order_by(Section.seq)
    ).all()
    return [SectionOut.model_validate(r) for r in rows]


@router.get("/{tender_id}/issues", response_model=IssuesOut)
def list_issues(tender_id: UUID, session: Session = Depends(get_session)) -> IssuesOut:
    tender = _get_tender(session, tender_id)
    rows = session.scalars(
        select(Issue).where(Issue.tender_id == tender_id).order_by(Issue.rule_id, Issue.id)
    ).all()
    items = [IssueOut.model_validate(r) for r in rows]
    stats = IssueStats(
        total=len(items),
        pass_=sum(1 for i in items if i.state == "pass"),
        must_fix=sum(1 for i in items if i.state == "must_fix"),
        unverifiable=sum(1 for i in items if i.state == "unverifiable"),
        can_export=bool((tender.meta or {}).get("can_export")),
    )
    return IssuesOut(stats=stats, items=items)


@router.get("/{tender_id}/selfcheck", response_model=SelfCheckResult)
def get_selfcheck(tender_id: UUID, session: Session = Depends(get_session)) -> SelfCheckResult:
    """读标自检：招标文件自身的矛盾清单（同一字段出现两种说法）。"""
    _get_tender(session, tender_id)
    return selfcheck.build(session, tender_id)


@router.get("/{tender_id}/anonymity")
def scan_anonymity(tender_id: UUID, session: Session = Depends(get_session)) -> dict:
    """暗标元数据 + 文档内部重复自检（独立检查包，不占 24 条规则编号）。"""
    _get_tender(session, tender_id)
    return anonymity.scan_tender(session, tender_id)


@router.put("/{tender_id}/anonymity/mode")
def set_anonymity_mode(
    tender_id: UUID,
    body: AnonymityModeIn,
    session: Session = Depends(get_session),
) -> dict:
    _get_tender(session, tender_id)
    try:
        anonymity.set_mode(session, tender_id, body.mode)
        return anonymity.scan_tender(session, tender_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{tender_id}/anonymity/ignore")
def ignore_anonymity_item(
    tender_id: UUID,
    body: AnonymityIgnoreIn,
    session: Session = Depends(get_session),
) -> dict:
    _get_tender(session, tender_id)
    try:
        anonymity.add_ignore(
            session,
            tender_id,
            kind=body.kind,
            key=body.key,
            fingerprint=body.fingerprint,
            note=body.note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return anonymity.scan_tender(session, tender_id)


@router.post("/{tender_id}/anonymity/ignore-duplicates")
def ignore_anonymity_duplicates(
    tender_id: UUID,
    body: AnonymityIgnoreDuplicatesIn,
    session: Session = Depends(get_session),
) -> dict:
    _get_tender(session, tender_id)
    try:
        anonymity.add_duplicate_ignores(
            session,
            tender_id,
            [{"key": item.key, "fingerprint": item.fingerprint} for item in body.items],
            note=body.note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return anonymity.scan_tender(session, tender_id)


@router.delete("/{tender_id}/anonymity/ignore/{kind}/{key}")
def remove_anonymity_ignore(
    tender_id: UUID,
    kind: str,
    key: str,
    session: Session = Depends(get_session),
) -> dict:
    _get_tender(session, tender_id)
    try:
        anonymity.remove_ignore(session, tender_id, kind=kind, key=key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return anonymity.scan_tender(session, tender_id)


@router.get("/{tender_id}/score-matrix")
def score_matrix(tender_id: UUID, session: Session = Depends(get_session)) -> dict:
    """评分点响应矩阵：评分项 → 章节 → 响应状态 / 关键词覆盖 / 关联规则。"""
    _get_tender(session, tender_id)
    return matrix.build(session, tender_id)


@router.get("/{tender_id}/decision-sheet")
def decision_sheet(tender_id: UUID, session: Session = Depends(get_session)) -> dict:
    """一页纸决策单：风险条、截标倒计时、三态汇总、评分覆盖与废标红线。"""
    _get_tender(session, tender_id)
    return decision.build(session, tender_id)


@router.get("/{tender_id}/pages/{page_no}")
def get_page(tender_id: UUID, page_no: int, session: Session = Depends(get_session)) -> dict:
    """招标原文单页文本，供页面做原文摘录与高亮。"""
    _get_tender(session, tender_id)
    row = session.scalar(
        select(Page).where(Page.tender_id == tender_id, Page.page_no == page_no)
    )
    if row is None:
        raise HTTPException(status_code=404, detail="这一页不存在")
    return {"page_no": row.page_no, "text": row.text or "", "tables": row.tables or []}


@router.get("/{tender_id}/pdf")
def get_tender_pdf(tender_id: UUID, session: Session = Depends(get_session)) -> FileResponse:
    """内联打开招标原件 PDF；配合 `#page=N` 可跳到指定页。"""
    tender = _get_tender(session, tender_id)
    cfg = get_settings()
    raw = (tender.meta or {}).get("pdf_path") or str(cfg.upload_dir / f"{tender.id}.pdf")
    path = Path(raw)
    try:
        inside = path.resolve().parent == cfg.upload_dir.resolve()
        exists = path.is_file()
    except OSError:
        inside, exists = False, False
    if not inside or not exists:
        raise HTTPException(status_code=404, detail="原始招标 PDF 已丢失，请重新上传")
    return FileResponse(
        path,
        media_type="application/pdf",
        filename=tender.filename,
        content_disposition_type="inline",
    )


@router.get("/{tender_id}/runs", response_model=RunsOut)
def list_runs(tender_id: UUID, session: Session = Depends(get_session)) -> RunsOut:
    _get_tender(session, tender_id)
    rows = session.scalars(
        select(Run).where(Run.tender_id == tender_id).order_by(Run.id.desc()).limit(200)
    ).all()
    return RunsOut(
        summary=RunSummary(**usage.summary(session, tender_id)),
        items=[RunOut.model_validate(r) for r in rows],
    )


@router.patch("/{tender_id}/sections/{section_id}", response_model=SectionOut)
def update_section(
    tender_id: UUID,
    section_id: int,
    body: SectionUpdateIn,
    session: Session = Depends(get_session),
) -> SectionOut:
    _get_tender(session, tender_id)
    active = session.scalar(
        select(Job).where(
            Job.tender_id == tender_id, Job.status.in_(("pending", "running"))
        )
    )
    if active is not None:
        raise HTTPException(status_code=409, detail="有任务在跑，等它结束再编辑章节")

    try:
        pipeline.update_section(
            tender_id,
            section_id,
            [b.model_dump(exclude_none=True) for b in body.blocks],
            body.version,
            body.title,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    session.expire_all()
    row = session.get(Section, section_id)
    if row is None:
        raise HTTPException(status_code=404, detail="章节不存在")
    audit.log_action(
        "section.update",
        object_type="section",
        object_id=section_id,
        tender_id=tender_id,
        detail={"seq": row.seq, "title": row.title, "version": row.version, "word_count": row.word_count},
    )
    return SectionOut.model_validate(row)


@router.get("/{tender_id}/sections/{section_id}/revisions", response_model=list[RevisionOut])
def list_section_revisions(
    tender_id: UUID, section_id: int, session: Session = Depends(get_session)
) -> list[RevisionOut]:
    _get_tender(session, tender_id)
    try:
        items = pipeline.list_revisions(tender_id, section_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return [RevisionOut(**item) for item in items]


@router.post(
    "/{tender_id}/sections/{section_id}/revisions/{revision_id}/restore",
    response_model=SectionOut,
)
def restore_section_revision(
    tender_id: UUID,
    section_id: int,
    revision_id: int,
    session: Session = Depends(get_session),
) -> SectionOut:
    _get_tender(session, tender_id)
    active = session.scalar(
        select(Job).where(
            Job.tender_id == tender_id, Job.status.in_(("pending", "running"))
        )
    )
    if active is not None:
        raise HTTPException(status_code=409, detail="有任务在跑，等它结束再恢复版本")

    try:
        pipeline.restore_revision(tender_id, section_id, revision_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    session.expire_all()
    row = session.get(Section, section_id)
    if row is None:
        raise HTTPException(status_code=404, detail="章节不存在")
    audit.log_action(
        "section.restore_revision",
        object_type="section",
        object_id=section_id,
        tender_id=tender_id,
        detail={"seq": row.seq, "revision_id": revision_id, "version": row.version},
    )
    return SectionOut.model_validate(row)


@router.get("/{tender_id}/placeholders", response_model=PlaceholdersOut)
def list_placeholders(
    tender_id: UUID, session: Session = Depends(get_session)
) -> PlaceholdersOut:
    _get_tender(session, tender_id)
    rows = session.scalars(
        select(Section).where(Section.tender_id == tender_id).order_by(Section.seq)
    ).all()
    items = find_placeholders(rows, get_settings().placeholder_patterns)
    return PlaceholdersOut(
        total=sum(p.count for p in items),
        items=[
            PlaceholderOut(
                section_id=p.section_id,
                seq=p.seq,
                title=p.title,
                pattern=p.pattern,
                location=p.location,
                snippet=p.snippet,
                count=p.count,
                block_index=p.block_index if p.block_index is not None else 0,
                row=p.row,
                col=p.col,
                version=p.version,
                occurrence=p.occurrence,
                offset=p.offset,
                kind=p.kind,
                context=p.context,
            )
            for p in items
        ],
    )


@router.post("/{tender_id}/fill-images", response_model=FillImageOut)
async def upload_fill_image(
    tender_id: UUID,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
) -> FillImageOut:
    """上传待填清单用的签字/盖章图片；占用空间计入项目，不写全局投标人模板。"""
    _get_tender(session, tender_id)
    data = await file.read()
    try:
        filename = fill_images.save(tender_id, data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    audit.log_action(
        "placeholder.image.upload",
        object_type="tender",
        object_id=tender_id,
        tender_id=tender_id,
        detail={"file": filename, "size": len(data)},
    )
    return FillImageOut(
        file=filename,
        marker=fill_images.marker(filename),
        url=fill_images.public_url(tender_id, filename),
    )


@router.get("/{tender_id}/fill-images/{filename}")
def get_fill_image(
    tender_id: UUID,
    filename: str,
    session: Session = Depends(get_session),
) -> FileResponse:
    _get_tender(session, tender_id)
    path = fill_images.resolve(tender_id, filename)
    if path is None:
        raise HTTPException(status_code=404, detail="签章图片不存在")
    return FileResponse(path, media_type="image/png" if path.suffix == ".png" else "image/jpeg")


@router.get("/{tender_id}/quote", response_model=QuoteOut)
def get_quote(tender_id: UUID, session: Session = Depends(get_session)) -> QuoteOut:
    tender = _get_tender(session, tender_id)
    quote = (tender.meta or {}).get("quote") or {}
    return QuoteOut(
        total=str(quote.get("total") or ""),
        items=[str(x) for x in quote.get("items") or []],
        stats=(tender.meta or {}).get("issue_stats") or {},
    )


@router.get("/{tender_id}/bidder-checklist")
def get_bidder_checklist(tender_id: UUID, session: Session = Depends(get_session)) -> dict:
    """读标后的投标人资料补充清单：对比招标要求与企业资料库，手动/自动流程共用。"""
    _get_tender(session, tender_id)
    return bidder_checklist.build_checklist(session, tender_id)


@router.put("/{tender_id}/quote", response_model=QuoteOut)
def save_quote(
    tender_id: UUID,
    body: QuoteIn,
    session: Session = Depends(get_session),
) -> QuoteOut:
    _get_tender(session, tender_id)
    active = session.scalar(
        select(Job).where(
            Job.tender_id == tender_id, Job.status.in_(("pending", "running"))
        )
    )
    if active is not None:
        raise HTTPException(status_code=409, detail="有任务在跑，等它结束再改报价")

    try:
        result = pipeline.set_quote(tender_id, body.total, body.items)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    audit.log_action(
        "quote.save",
        object_type="tender",
        object_id=tender_id,
        tender_id=tender_id,
        detail={"total": body.total, "items": len(body.items)},
    )
    return QuoteOut(**result)


def _tech_response(session: Session, tender: Tender, **overrides) -> TechParamsOut:
    ctx = pipeline.tech_params_context(session, tender)
    items = overrides.pop("items", None)
    if items is None:
        items = tech_service.normalize_tech_items((tender.meta or {}).get("tech_params") or [])
    stats = overrides.pop("stats", (tender.meta or {}).get("issue_stats") or {})
    return TechParamsOut(items=items, stats=stats, **ctx, **overrides)


@router.get("/{tender_id}/tech-params", response_model=TechParamsOut)
def get_tech_params(tender_id: UUID, session: Session = Depends(get_session)) -> TechParamsOut:
    tender = _get_tender(session, tender_id)
    return _tech_response(session, tender)


@router.post("/{tender_id}/tech-params/auto", response_model=TechParamsOut)
def auto_generate_tech_params(
    tender_id: UUID, session: Session = Depends(get_session)
) -> TechParamsOut:
    cfg = get_settings()
    tender = _get_tender(session, tender_id)
    active = session.scalar(
        select(Job).where(
            Job.tender_id == tender_id, Job.status.in_(("pending", "running"))
        )
    )
    if active is not None:
        raise HTTPException(status_code=409, detail="有任务在跑，等它结束再自动生成技术参数")

    try:
        result = pipeline.auto_generate_tech_params(tender_id, cfg, force=True)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    audit.log_action(
        "tech_params.auto",
        object_type="tender",
        object_id=tender_id,
        tender_id=tender_id,
        detail={
            "items": len(result.get("items") or []),
            "section": result.get("section") or {},
        },
    )
    session.expire_all()
    tender = _get_tender(session, tender_id)
    return _tech_response(
        session,
        tender,
        items=result.get("items") or [],
        stats=result.get("stats") or {},
        warnings=result.get("warnings") or [],
        section=result.get("section") or {},
        auto=result.get("meta") or {},
    )


@router.put("/{tender_id}/tech-params", response_model=TechParamsOut)
def save_tech_params(
    tender_id: UUID,
    body: TechParamsIn,
    session: Session = Depends(get_session),
) -> TechParamsOut:
    _get_tender(session, tender_id)
    active = session.scalar(
        select(Job).where(
            Job.tender_id == tender_id, Job.status.in_(("pending", "running"))
        )
    )
    if active is not None:
        raise HTTPException(status_code=409, detail="有任务在跑，等它结束再改技术参数")

    try:
        result = pipeline.set_tech_params(
            tender_id, [x.model_dump() for x in body.items]
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    audit.log_action(
        "tech_params.save",
        object_type="tender",
        object_id=tender_id,
        tender_id=tender_id,
        detail={"items": len(body.items)},
    )
    session.expire_all()
    tender = _get_tender(session, tender_id)
    return _tech_response(session, tender, stats=result.get("stats") or {})


@router.put("/{tender_id}/tech-params/products", response_model=TechParamsOut)
def save_tech_products(
    tender_id: UUID,
    body: TechProductSelectionIn,
    session: Session = Depends(get_session),
) -> TechParamsOut:
    _get_tender(session, tender_id)
    try:
        result = pipeline.save_tech_product_selection(tender_id, body.selected_products)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    audit.log_action(
        "tech_params.products.save",
        object_type="tender",
        object_id=tender_id,
        tender_id=tender_id,
        detail={"selected": len(body.selected_products), "matched": result.get("matched", 0)},
    )
    return TechParamsOut(
        items=result.get("items") or [],
        stats=result.get("stats") or {},
        product_options=result.get("product_options") or [],
        selected_products=result.get("selected_products") or [],
    )


@router.post("/{tender_id}/placeholders/fill", response_model=SectionOut)
def fill_one_placeholder(
    tender_id: UUID,
    body: PlaceholderFillIn,
    session: Session = Depends(get_session),
) -> SectionOut:
    _get_tender(session, tender_id)
    active = session.scalar(
        select(Job).where(
            Job.tender_id == tender_id, Job.status.in_(("pending", "running"))
        )
    )
    if active is not None:
        raise HTTPException(status_code=409, detail="有任务在跑，等它结束再填入")

    try:
        pipeline.fill_placeholder(
            tender_id,
            body.section_id,
            body.version,
            body.block_index,
            body.pattern,
            body.value,
            row=body.row,
            col=body.col,
            occurrence=body.occurrence,
            offset=body.offset,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    session.expire_all()
    row = session.get(Section, body.section_id)
    if row is None:
        raise HTTPException(status_code=404, detail="章节不存在")
    audit.log_action(
        "placeholder.fill",
        object_type="section",
        object_id=body.section_id,
        tender_id=tender_id,
        detail={"pattern": body.pattern, "seq": row.seq, "version": row.version},
    )
    return SectionOut.model_validate(row)


@router.post("/{tender_id}/autofill", response_model=FillOut)
def autofill(
    tender_id: UUID,
    body: FillIn,
    session: Session = Depends(get_session),
) -> FillOut:
    _get_tender(session, tender_id)
    active = session.scalar(
        select(Job).where(
            Job.tender_id == tender_id, Job.status.in_(("pending", "running"))
        )
    )
    if active is not None:
        raise HTTPException(status_code=409, detail="有任务在跑，等它结束再回填")

    profile_row = bidder_profiles.profile_for_tender(session, tender_id)
    profile = (
        {key: getattr(profile_row, key) or "" for key in fill.PROFILE_FIELDS}
        if profile_row is not None
        else {}
    )
    facts: dict[str, str] = {}
    for fact in session.scalars(select(TenderFact).where(TenderFact.tender_id == tender_id)):
        value = (fact.value or "").strip()
        if not value:
            continue
        unit = (fact.unit or "").strip()
        if unit and unit not in value:
            value = f"{value} {unit}"
        facts[fact.fact_key] = value
    tender_row = session.get(Tender, tender_id)
    quote = ((tender_row.meta or {}).get("quote") or {}) if tender_row is not None else {}
    if str(quote.get("total") or "").strip():
        facts["bid_total"] = str(quote["total"]).strip()
    rows = session.scalars(
        select(Section).where(Section.tender_id == tender_id).order_by(Section.seq)
    ).all()
    placeholders = find_placeholders(rows, get_settings().placeholder_patterns)
    suggestions = fill.suggest(placeholders, profile, facts, quote=quote)

    if body.dry_run:
        items = suggestions
        if body.high_only:
            items = [s for s in suggestions if s["confidence"] == "high"]
        return FillOut(items=items)

    skipped: list[str] = []
    if body.items:
        # 按“当前全部待填清单”校验，而不是只认有建议值的条目：
        # 没有档案可匹配的空位（例如手填说明、勾选项）也能批量提交；
        # 位置/序号对不上时明确报冲突，不再静默丢条目。
        by_key = {}
        by_occurrence = {}
        for p in placeholders:
            base = (
                p.section_id,
                p.block_index if p.block_index is not None else 0,
                p.row,
                p.col,
                p.pattern,
                p.occurrence,
            )
            by_key[(base, p.offset)] = p
            by_occurrence[base] = p
        chosen: list[dict] = []
        seen: set[tuple] = set()
        for picked in body.items:
            value = picked.value.strip()
            if not value:
                skipped.append(f"{picked.pattern}（空值，跳过）")
                continue
            base = (
                picked.section_id,
                picked.block_index if picked.block_index is not None else 0,
                picked.row,
                picked.col,
                picked.pattern,
                picked.occurrence,
            )
            origin = (
                by_key.get((base, picked.offset))
                if picked.offset is not None
                else by_occurrence.get(base)
            )
            if origin is None:
                skipped.append(f"{picked.pattern}（位置已变化）")
                continue
            dedupe = (base, origin.offset)
            if dedupe in seen:
                continue
            seen.add(dedupe)
            chosen.append(
                {
                    "section_id": origin.section_id,
                    "seq": origin.seq,
                    "title": origin.title,
                    "pattern": origin.pattern,
                    "block_index": origin.block_index or 0,
                    "row": origin.row,
                    "col": origin.col,
                    "version": origin.version,
                    "occurrence": origin.occurrence,
                    "offset": origin.offset,
                    "value": value,
                }
            )
        if not chosen:
            detail = "所选占位符已变化或没有有效内容，请刷新待填清单后重试"
            if skipped:
                detail += "：" + "、".join(skipped[:3])
            raise HTTPException(status_code=409, detail=detail)
        suggestions = chosen
    elif body.high_only:
        suggestions = [s for s in suggestions if s["confidence"] == "high"]

    result = pipeline.apply_fills(tender_id, suggestions)
    audit.log_action(
        "autofill.apply",
        object_type="tender",
        object_id=tender_id,
        tender_id=tender_id,
        detail={"applied": result["replaced"], "sections": result["sections"]},
    )
    return FillOut(items=[], applied=result["replaced"], sections=result["sections"], skipped=skipped)


@router.post(
    "/{tender_id}/sections/{section_id}/regenerate",
    response_model=JobOut,
    status_code=202,
)
def regenerate_section(
    tender_id: UUID,
    section_id: int,
    session: Session = Depends(get_session),
) -> JobOut:
    _get_tender(session, tender_id)
    row = session.get(Section, section_id)
    if row is None or row.tender_id != tender_id:
        raise HTTPException(status_code=404, detail="章节不存在")
    active = session.scalar(
        select(Job).where(
            Job.tender_id == tender_id,
            Job.status.in_(("pending", "running")),
        )
    )
    if active is not None:
        raise HTTPException(status_code=409, detail="有任务在跑，等它结束再重跑本章")

    job = jobs.enqueue(
        session, tender_id, "section", {"section_id": section_id, "seq": row.seq}
    )
    audit.record(
        session,
        "section.regenerate",
        object_type="section",
        object_id=section_id,
        tender_id=tender_id,
        detail={"seq": row.seq, "title": row.title, "job_id": job.id},
    )
    session.commit()
    return JobOut.model_validate(job)


@router.post(
    "/{tender_id}/sections/{section_id}/rewrite",
    response_model=JobOut,
    status_code=202,
)
def rewrite_section_block(
    tender_id: UUID,
    section_id: int,
    body: RewriteIn,
    session: Session = Depends(get_session),
) -> JobOut:
    """提交段落改写任务（扩写/润色/缩写/重写），先出预览，再决定是否应用。"""
    _get_tender(session, tender_id)
    row = session.get(Section, section_id)
    if row is None or row.tender_id != tender_id:
        raise HTTPException(status_code=404, detail="章节不存在")
    active = session.scalar(
        select(Job).where(
            Job.tender_id == tender_id,
            Job.status.in_(("pending", "running")),
        )
    )
    if active is not None:
        raise HTTPException(status_code=409, detail="有任务在跑，等它结束再改写段落")
    blocks = row.blocks or []
    if body.block_index < 0 or body.block_index >= len(blocks):
        raise HTTPException(status_code=409, detail="段落位置已变化，请刷新章节后重试")
    block = blocks[body.block_index]
    if block.get("type") != "text":
        raise HTTPException(status_code=400, detail="目前只支持改写文本段落，表格请手工编辑")
    if not str(block.get("text") or "").strip():
        raise HTTPException(status_code=400, detail="这一段是空的，请先输入内容再改写")
    if body.mode not in pipeline.REWRITE_MODES:
        raise HTTPException(status_code=400, detail=f"不支持的改写模式：{body.mode}")
    if body.target_words is not None and not (40 <= body.target_words <= 4000):
        raise HTTPException(status_code=400, detail="目标字数需在 40–4000 之间")

    job = jobs.enqueue(
        session,
        tender_id,
        "rewrite",
        {
            "section_id": section_id,
            "block_index": body.block_index,
            "mode": body.mode,
            "target_words": body.target_words,
            "instruction": body.instruction.strip()[:500],
            "use_materials": body.use_materials,
        },
    )
    audit.record(
        session,
        "section.rewrite_request",
        object_type="section",
        object_id=section_id,
        tender_id=tender_id,
        detail={
            "seq": row.seq,
            "title": row.title,
            "block_index": body.block_index,
            "mode": body.mode,
            "job_id": job.id,
        },
    )
    session.commit()
    return JobOut.model_validate(job)


@router.get("/{tender_id}/rewrites/{rewrite_id}", response_model=RewriteOut)
def get_rewrite_suggestion(
    tender_id: UUID,
    rewrite_id: UUID,
    session: Session = Depends(get_session),
) -> RewriteOut:
    _get_tender(session, tender_id)
    suggestion = session.get(RewriteSuggestion, rewrite_id)
    if suggestion is None or suggestion.tender_id != tender_id:
        raise HTTPException(status_code=404, detail="改写建议不存在")
    return RewriteOut.model_validate(suggestion)


@router.post("/{tender_id}/rewrites/{rewrite_id}/apply", response_model=SectionOut)
def apply_rewrite_suggestion(
    tender_id: UUID,
    rewrite_id: UUID,
    session: Session = Depends(get_session),
) -> SectionOut:
    _get_tender(session, tender_id)
    active = session.scalar(
        select(Job).where(
            Job.tender_id == tender_id,
            Job.status.in_(("pending", "running")),
        )
    )
    if active is not None:
        raise HTTPException(status_code=409, detail="有任务在跑，等它结束再应用改写")
    suggestion = session.get(RewriteSuggestion, rewrite_id)
    if suggestion is None or suggestion.tender_id != tender_id:
        raise HTTPException(status_code=404, detail="改写建议不存在")
    section_id = suggestion.section_id
    try:
        pipeline.apply_rewrite(tender_id, rewrite_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    session.expire_all()
    row = session.get(Section, section_id)
    if row is None:
        raise HTTPException(status_code=404, detail="章节不存在")
    audit.log_action(
        "section.rewrite_apply",
        object_type="section",
        object_id=section_id,
        tender_id=tender_id,
        detail={
            "seq": row.seq,
            "rewrite_id": str(rewrite_id),
            "version": row.version,
            "word_count": row.word_count,
        },
    )
    return SectionOut.model_validate(row)


@router.post("/{tender_id}/rewrites/{rewrite_id}/discard")
def discard_rewrite_suggestion(
    tender_id: UUID,
    rewrite_id: UUID,
    session: Session = Depends(get_session),
) -> dict:
    _get_tender(session, tender_id)
    ok = pipeline.discard_rewrite(tender_id, rewrite_id)
    if not ok:
        raise HTTPException(status_code=404, detail="改写建议不存在")
    audit.log_action(
        "section.rewrite_discard",
        object_type="section",
        tender_id=tender_id,
        detail={"rewrite_id": str(rewrite_id)},
    )
    return {"discarded": True}


@router.post("/{tender_id}/review", response_model=JobOut, status_code=202)
def start_review(tender_id: UUID, session: Session = Depends(get_session)) -> JobOut:
    """启动独立审查子 Agent：单独上下文复核成稿，只给建议不改正文。"""
    tender = _get_tender(session, tender_id)
    active = session.scalar(
        select(Job).where(
            Job.tender_id == tender_id, Job.status.in_(("pending", "running"))
        )
    )
    if active is not None:
        raise HTTPException(status_code=409, detail="有任务在跑，等它结束再审查")
    job = jobs.enqueue(session, tender_id, "review", {})
    audit.record(
        session,
        "review.request",
        object_type="tender",
        object_id=tender_id,
        tender_id=tender_id,
        detail={"job_id": job.id, "filename": tender.filename},
    )
    session.commit()
    return JobOut.model_validate(job)


@router.get("/{tender_id}/review")
def get_review(tender_id: UUID, session: Session = Depends(get_session)) -> dict:
    """读取最近一次独立审查结果；没有审查过返回空结构。"""
    tender = _get_tender(session, tender_id)
    data = (tender.meta or {}).get("ai_review")
    if not isinstance(data, dict):
        return {
            "at": None,
            "model": None,
            "stale": False,
            "stale_reason": None,
            "stats": None,
            "findings": [],
        }
    return data


@router.post("/{tender_id}/assist-fix/proposals")
def create_assist_fix_proposal(
    tender_id: UUID,
    body: AssistFixProposalIn,
    session: Session = Depends(get_session),
) -> dict:
    """针对一条检查问题生成 AI 辅助修复建议（只预览，不改正文）。"""
    _get_tender(session, tender_id)
    try:
        return assist_fix.propose_assist_fix(tender_id, body.model_dump())
    except assist_fix.AssistFixError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.get("/{tender_id}/assist-fix/proposals")
def list_assist_fix_proposals(
    tender_id: UUID,
    limit: int = Query(10, ge=1, le=50),
    session: Session = Depends(get_session),
) -> dict:
    _get_tender(session, tender_id)
    return {"items": assist_fix.list_proposals(tender_id, limit=limit)}


@router.post("/{tender_id}/assist-fix/proposals/{proposal_id}/apply")
def apply_assist_fix_proposal(
    tender_id: UUID,
    proposal_id: UUID,
    session: Session = Depends(get_session),
) -> dict:
    """确认应用 AI 辅助修复：写回章节、留版本快照并自动重检。"""
    _get_tender(session, tender_id)
    try:
        result = assist_fix.apply_proposal(tender_id, proposal_id)
    except assist_fix.AssistFixError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    audit.record(
        session,
        "assist_fix.apply",
        object_type="tender",
        object_id=tender_id,
        tender_id=tender_id,
        detail={"proposal_id": str(proposal_id), "section_seq": result.get("section_seq")},
    )
    session.commit()
    return result


@router.post("/{tender_id}/assist-fix/proposals/{proposal_id}/discard")
def discard_assist_fix_proposal(
    tender_id: UUID,
    proposal_id: UUID,
    session: Session = Depends(get_session),
) -> dict:
    _get_tender(session, tender_id)
    try:
        return assist_fix.discard_proposal(tender_id, proposal_id)
    except assist_fix.AssistFixError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.post("/{tender_id}/assist-fix/proposals/{proposal_id}/rollback")
def rollback_assist_fix_proposal(
    tender_id: UUID,
    proposal_id: UUID,
    session: Session = Depends(get_session),
) -> dict:
    """回滚一次已应用的 AI 辅助修复。"""
    _get_tender(session, tender_id)
    try:
        result = assist_fix.rollback_proposal(tender_id, proposal_id)
    except assist_fix.AssistFixError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    audit.record(
        session,
        "assist_fix.rollback",
        object_type="tender",
        object_id=tender_id,
        tender_id=tender_id,
        detail={"proposal_id": str(proposal_id), "section_seq": result.get("section_seq")},
    )
    session.commit()
    return result


@router.post("/{tender_id}/export/jobs", response_model=JobOut, status_code=202)
def export_job(
    tender_id: UUID,
    toc: bool = Query(False, description="是否先渲染一遍写入目录页码（需要 Word 或 LibreOffice）"),
    verify: bool = Query(False, description="导出后渲染成品并核对页码（需要 Word 或 LibreOffice，较慢）"),
    checklist: bool = Query(True, description="是否附带内部用的待填清单附录"),
    session: Session = Depends(get_session),
) -> JobOut:
    """把导出丢进任务队列：页面不用干等一次 20 秒以上的请求。"""
    _get_tender(session, tender_id)
    active = session.scalar(
        select(Job).where(
            Job.tender_id == tender_id, Job.status.in_(("pending", "running"))
        )
    )
    if active is not None:
        raise HTTPException(status_code=409, detail="有任务在跑，等它结束再导出")
    job = jobs.enqueue(
        session, tender_id, "export", {"toc": toc, "verify": verify, "checklist": checklist}
    )
    audit.record(
        session,
        "export.request",
        object_type="tender",
        object_id=tender_id,
        tender_id=tender_id,
        detail={"toc": toc, "verify": verify, "checklist": checklist, "job_id": job.id},
    )
    session.commit()
    return JobOut.model_validate(job)


@router.put("/{tender_id}/template", response_model=TenderOut)
def select_template(
    tender_id: UUID,
    body: TemplateSelectIn,
    session: Session = Depends(get_session),
) -> TenderOut:
    """为当前项目选择模板：auto（默认推荐）/ builtin（内置）/ 模板库 id。"""
    tender = _get_tender(session, tender_id)
    selected = (body.template_id or "auto").strip()
    if selected not in ("auto", "builtin"):
        entry = get_library_template(selected)
        if entry is None:
            raise HTTPException(status_code=404, detail="模板不存在，可能已被删除")
        mode_info = anonymity.resolve_mode(session, tender)
        if mode_info["effective"] == "dark" and entry.get("bid_mode") == "open":
            raise HTTPException(status_code=400, detail="暗标项目不能选择明标公司模板，请改用暗标模板或通用模板")
    before = resolve_project_template(session, tender)["path"]
    tender.meta = {**(tender.meta or {}), "template_id": selected}
    session.commit()
    session.refresh(tender)
    after_info = resolve_project_template(session, tender)
    if before != after_info["path"]:
        pipeline.mark_export_evidence_stale(tender_id, "项目模板已更换，分页可能变化")
    audit.log_action(
        "template.select",
        object_type="tender",
        object_id=tender_id,
        tender_id=tender_id,
        detail={
            "selected": selected,
            "resolved_id": after_info["id"],
            "resolved_source": after_info["source"],
        },
    )
    return _tender_out(session, tender)


@router.post("/{tender_id}/export/template", response_model=TenderOut)
async def upload_template(
    tender_id: UUID,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
) -> TenderOut:
    """公司模板：只继承样式（字体字号、纸张、页边距），正文仍由智标生成。"""
    tender = _get_tender(session, tender_id)
    name = (file.filename or "").strip()
    # 浏览器偶尔会把中文文件名编码成无扩展名的乱码，这时靠内容校验兜底
    if "." in name and not name.lower().endswith(".docx"):
        raise HTTPException(status_code=400, detail="只支持 .docx 模板（.doc 请先用 Word 另存为 .docx）")
    data = await file.read()
    try:
        save_template(tender_id, data)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    tender.meta = {**(tender.meta or {}), "template_id": "legacy"}
    session.commit()
    pipeline.mark_export_evidence_stale(tender_id, "公司模板已更换，分页可能变化")
    session.refresh(tender)
    audit.log_action(
        "template.upload",
        object_type="tender",
        object_id=tender_id,
        tender_id=tender_id,
        detail={"filename": name, "size": len(data)},
    )
    return _tender_out(session, tender)


@router.delete("/{tender_id}/export/template", response_model=TenderOut)
def remove_template(tender_id: UUID, session: Session = Depends(get_session)) -> TenderOut:
    tender = _get_tender(session, tender_id)
    if delete_template(tender_id):
        if (tender.meta or {}).get("template_id") == "legacy":
            tender.meta = {**(tender.meta or {}), "template_id": "builtin"}
            session.commit()
        pipeline.mark_export_evidence_stale(tender_id, "公司模板已移除，分页可能变化")
    session.refresh(tender)
    audit.log_action(
        "template.delete",
        object_type="tender",
        object_id=tender_id,
        tender_id=tender_id,
    )
    return _tender_out(session, tender)


@router.get("/{tender_id}/export/history")
def export_history(tender_id: UUID, session: Session = Depends(get_session)) -> dict:
    """最近 10 次导出的登记，最新在前；每条都能按 file 名下载。"""
    tender = _get_tender(session, tender_id)
    items = (tender.meta or {}).get("export_history") or []
    return {"items": [item for item in items if isinstance(item, dict)]}


@router.delete("/{tender_id}/export/history")
def delete_export_history_item(
    tender_id: UUID,
    file: str = Query(..., description="要删除的历史成品文件名"),
    session: Session = Depends(get_session),
) -> dict:
    """删掉一条历史成品：登记与文件一起删；删到最新一份时 last_export 顺位。"""
    _get_tender(session, tender_id)
    try:
        result = pipeline.remove_export(tender_id, file)
    except RuntimeError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    audit.log_action(
        "export.delete",
        object_type="tender",
        object_id=tender_id,
        tender_id=tender_id,
        detail={"file": file},
    )
    return result


@router.delete("/{tender_id}/export/history/prune")
def prune_export_history_route(
    tender_id: UUID,
    keep: int = Query(1, ge=0, le=9, description="保留最近几份，0 表示全清"),
    session: Session = Depends(get_session),
) -> dict:
    """一键清理旧成品，默认只留最新一份。"""
    _get_tender(session, tender_id)
    try:
        result = pipeline.prune_export_history(tender_id, keep=keep)
    except RuntimeError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    audit.log_action(
        "export.prune",
        object_type="tender",
        object_id=tender_id,
        tender_id=tender_id,
        detail={"keep": keep, "removed": result.get("removed") if isinstance(result, dict) else None},
    )
    return result


@router.get("/{tender_id}/check/report")
def check_report(
    tender_id: UUID, session: Session = Depends(get_session)
) -> FileResponse:
    """导出自查表：三态结论、必须修、无法核验、待填清单，一份 docx。"""
    tender = _get_tender(session, tender_id)
    active = session.scalar(
        select(Job).where(
            Job.tender_id == tender_id, Job.status.in_(("pending", "running"))
        )
    )
    if active is not None:
        raise HTTPException(status_code=409, detail="有任务在跑，等它结束再导出自查表")
    try:
        path = checkreport.build_and_save(tender_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    audit.log_action(
        "checkreport.export",
        object_type="tender",
        object_id=tender_id,
        tender_id=tender_id,
        detail={"filename": path.name},
    )
    stem = Path(tender.filename).stem or "投标文件"
    return FileResponse(
        path,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename=f"{stem}_自查表.docx",
    )


@router.get("/{tender_id}/export/download")
def export_download(
    tender_id: UUID,
    file: str | None = Query(None, description="历史里的成品文件名；不传取最近一次"),
    session: Session = Depends(get_session),
) -> FileResponse:
    """下载成品；只放行登记过（当前或历史）的文件名，不按页面传的路径找文件。"""
    tender = _get_tender(session, tender_id)
    cfg = get_settings()
    meta = tender.meta or {}
    entries = [meta.get("last_export") or {}] + list(meta.get("export_history") or [])
    allowed = {str(e.get("file") or "") for e in entries if isinstance(e, dict)}
    name = file or str((meta.get("last_export") or {}).get("file") or "")
    if not name or name not in allowed:
        raise HTTPException(status_code=404, detail="这个成品没有登记，先点「导出 docx」")
    path = cfg.export_dir / name
    if not path.exists() or path.resolve().parent != cfg.export_dir.resolve():
        raise HTTPException(status_code=404, detail="成品文件已丢失，重新导出一次")
    matched = next((e for e in entries if isinstance(e, dict) and e.get("file") == name), {})
    return FileResponse(
        path,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename=str(matched.get("filename") or path.name),
    )


@router.get("/{tender_id}/export")
def export_docx(
    tender_id: UUID,
    toc: bool = Query(False, description="是否先渲染一遍写入目录页码（需要 Word 或 LibreOffice）"),
    verify: bool = Query(False, description="导出后渲染成品并核对页码（需要 Word 或 LibreOffice，较慢）"),
    checklist: bool = Query(True, description="是否附带内部用的待填清单附录"),
    session: Session = Depends(get_session),
) -> FileResponse:
    tender = _get_tender(session, tender_id)
    cfg = get_settings()
    cfg.ensure_dirs()

    stem = Path(tender.filename).stem or "投标文件"
    out = pipeline.export_out_path(tender_id)
    try:
        pipeline.export_tender(tender_id, out, with_toc=toc, verify=verify, with_checklist=checklist)
        pipeline.record_export(tender_id, out, toc, verify, checklist)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    audit.log_action(
        "export.sync",
        object_type="tender",
        object_id=tender_id,
        tender_id=tender_id,
        detail={"file": out.name, "toc": toc, "verify": verify, "checklist": checklist},
    )

    download_name = f"{stem}_投标文件.docx"
    return FileResponse(
        out,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename=download_name,
    )


@router.delete("/{tender_id}")
def delete_tender(
    tender_id: UUID,
    purge: bool = Query(False, description="true 时彻底删除（不进回收站），仅供脚本与冒烟"),
    session: Session = Depends(get_session),
) -> dict:
    """默认把项目放进回收站，产物文件保留；``purge=true`` 才真正清库清盘。"""
    tender = _get_any_tender(session, tender_id)
    filename = tender.filename
    try:
        if purge:
            tender_admin.purge_tender(tender_id)
        else:
            tender_admin.soft_delete_tender(tender_id)
    except tender_admin.TenderBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    session.commit()
    audit.log_action(
        "tender.purge" if purge else "tender.delete",
        object_type="tender",
        object_id=tender_id,
        tender_id=tender_id,
        detail={"filename": filename},
    )
    return {"deleted": True, "purged": purge}


@router.post("/{tender_id}/restore", response_model=TenderOut)
def restore_tender(tender_id: UUID, session: Session = Depends(get_session)) -> TenderOut:
    _get_any_tender(session, tender_id)
    if not tender_admin.restore_tender(tender_id):
        raise HTTPException(status_code=409, detail="项目不在回收站里")
    session.expire_all()
    audit.log_action("tender.restore", object_type="tender", object_id=tender_id, tender_id=tender_id)
    return _tender_out(session, _get_tender(session, tender_id))


@router.post("/{tender_id}/purge")
def purge_tender(tender_id: UUID, session: Session = Depends(get_session)) -> dict:
    """彻底删除：库行、任务、上传 PDF、成品、artifacts、公司模板一起清。"""
    tender = _get_any_tender(session, tender_id)
    filename = tender.filename
    try:
        tender_admin.purge_tender(tender_id)
    except tender_admin.TenderBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    session.commit()
    audit.log_action(
        "tender.purge",
        object_type="tender",
        object_id=tender_id,
        tender_id=tender_id,
        detail={"filename": filename},
    )
    return {"purged": True}


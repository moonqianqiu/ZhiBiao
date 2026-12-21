"""命令行入口：手工验证各个阶段，不依赖 HTTP。

用法：
    uv run python -m app.cli parse samples/6055594244948.pdf --no-tables
    uv run python -m app.cli initdb
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from app.config import get_settings


def cmd_parse(args: argparse.Namespace) -> int:
    from app.parsing import parse_tender

    cfg = get_settings()
    result = parse_tender(args.pdf, cfg, with_tables=not args.no_tables)

    print(f"文件：{result.source}")
    print(f"页数：{result.page_count}  章节：{len(result.sections)}  目录页：{result.toc_pages[:8]}")
    print(f"{'seq':>4} {'lvl':>3} {'起':>4} {'止':>4}  {'方式':<8} 标题")
    for s in result.sections:
        print(f"{s.seq:>4} {s.level:>3} {s.start_page:>4} {s.end_page:>4}  {s.detect_by:<8} {s.title[:50]}")
    if result.warnings:
        print("警告：")
        for w in result.warnings:
            print(f"  - {w}")

    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(result.model_dump_json(indent=2), encoding="utf-8")
        print(f"已写出：{out}")
    return 0


def cmd_extract(args: argparse.Namespace) -> int:
    from app.extraction import extract_all
    from app.llm.client import LLMClient
    from app.parsing import parse_tender

    cfg = get_settings()
    parsed = parse_tender(args.pdf, cfg, with_tables=False)
    llm = LLMClient(cfg)
    if not llm.available:
        print("LLM 未配置，请先填 .env 里的 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL")
        return 2

    modules = tuple(args.modules.split(",")) if args.modules else None
    result = extract_all(parsed, llm, cfg, modules=modules, progress=lambda m: print(f"  · {m}"))

    print(f"\n台账：{result.stats()}")
    print(f"{'fact_key':<22} {'state':<13} {'page':>4}  value")
    for f in result.facts:
        print(f"{f.fact_key:<22} {f.state:<13} {(f.page or 0):>4}  {f.value[:48]}")

    if result.scores:
        print(f"\n评分项 {len(result.scores)} 条，前 5 条：")
        for s in result.scores[:5]:
            print(f"  p{s.page} {s.factor[:20]:<20} 分值={s.max_score} {s.standard[:30]}")
    if result.rejects:
        print(f"\n否决条款 {len(result.rejects)} 条，前 5 条：")
        for r in result.rejects[:5]:
            print(f"  [{r.stage}] p{r.page} {r.clause[:50]}")
    if result.formats:
        print(f"\n格式要求 {len(result.formats)} 条，前 5 条：")
        for f in result.formats[:5]:
            print(f"  p{f.page} {f.title[:40]}")

    if result.warnings:
        print("\n警告：")
        for w in result.warnings:
            print(f"  - {w}")

    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(result.model_dump_json(indent=2), encoding="utf-8")
        print(f"已写出：{out}")
    return 0


def cmd_initdb(args: argparse.Namespace) -> int:
    from app.core.db import engine
    from app.core.models import Base

    if getattr(args, "drop", False):
        Base.metadata.drop_all(engine)
        print("已删除全部表")
    Base.metadata.create_all(engine)
    print("建表完成：", ", ".join(sorted(Base.metadata.tables)))
    return 0


def cmd_user(args: argparse.Namespace) -> int:
    """本地账号管理：首次初始化管理员、查看账号、重置密码。"""
    import getpass

    from sqlalchemy import select

    from app.core.db import SessionLocal
    from app.core.models import User
    from app.services import audit
    from app.services import auth as auth_service

    with SessionLocal() as session:
        if args.user_cmd == "create":
            password = args.password or getpass.getpass("密码（至少 8 位）：")
            try:
                user = auth_service.create_user(
                    session,
                    username=args.username,
                    password=password,
                    display_name=args.display_name,
                    role=args.role,
                )
            except ValueError as exc:
                print(f"创建失败：{exc}")
                return 2
            audit.record(
                session,
                "user.create",
                object_type="user",
                object_id=user.id,
                detail={"username": user.username, "role": user.role, "via": "cli"},
            )
            session.commit()
            print(f"已创建用户：{user.username}（{user.display_name}，{user.role}）")
            return 0

        if args.user_cmd == "list":
            rows = session.scalars(select(User).order_by(User.created_at.asc())).all()
            if not rows:
                print("还没有账号。可用 `python -m app.cli user create --username admin --role admin` 初始化。")
                return 0
            print(f"{'username':<20} {'role':<8} {'active':<6} {'display_name':<16} last_login")
            for u in rows:
                last = u.last_login_at.strftime("%Y-%m-%d %H:%M") if u.last_login_at else "-"
                print(
                    f"{u.username:<20} {u.role:<8} {str(u.is_active):<6} "
                    f"{(u.display_name or ''):<16} {last}"
                )
            return 0

        if args.user_cmd == "reset-password":
            user = auth_service.get_user_by_username(session, args.username)
            if user is None:
                print(f"用户不存在：{args.username}")
                return 2
            password = args.password or getpass.getpass("新密码（至少 8 位）：")
            try:
                auth_service.set_password(session, user, password)
            except ValueError as exc:
                print(f"重置失败：{exc}")
                return 2
            audit.record(
                session,
                "user.reset_password",
                object_type="user",
                object_id=user.id,
                detail={"username": user.username, "via": "cli"},
            )
            session.commit()
            print(f"已重置密码：{user.username}（旧会话已失效）")
            return 0

    print("未知 user 子命令")
    return 2


def cmd_load(args: argparse.Namespace) -> int:
    """把 parse / extract / outline / gen 四份结果落库，并顺手跑一遍规则把 issues 写进去。"""
    from sqlalchemy import select

    from app.checks import run_checks
    from app.checks.build import build_context
    from app.core import repo
    from app.core.db import SessionLocal
    from app.core.models import BidderProfile, Section

    parse = json.loads(Path(args.parse).read_text(encoding="utf-8"))
    extracts = [json.loads(Path(p).read_text(encoding="utf-8")) for p in args.extract]
    # 抽取常分几次跑（台账一次、评分/格式一次），按模块取第一份非空的结果
    extract = {
        key: next((d[key] for d in extracts if d.get(key)), [])
        for key in ("facts", "scores", "rejects", "formats")
    }
    outline = json.loads(Path(args.outline).read_text(encoding="utf-8"))
    gen = json.loads(Path(args.gen).read_text(encoding="utf-8"))

    filename = args.filename or Path(parse.get("source") or args.parse).name
    with SessionLocal() as session, session.begin():
        tender = repo.upsert_tender(
            session, filename, int(parse.get("page_count") or 0), {"parse": str(args.parse)}
        )
        pages, doc_sections = repo.store_parse(session, tender.id, parse)
        ex = repo.store_extraction(session, tender.id, extract)
        section_rows = repo.store_generation(session, tender.id, gen)

        db_ids = {s.seq: s.id for s in session.scalars(select(Section).where(Section.tender_id == tender.id))}
        id_to_seq = {s["id"]: s["seq"] for s in outline.get("sections", [])}
        section_map = {oid: db_ids[seq] for oid, seq in id_to_seq.items() if seq in db_ids}

        from app.services import bidder_profiles

        profile = bidder_profiles.profile_for_tender(session, tender)
        report = run_checks(
            build_context(
                extract,
                outline,
                gen,
                quote=(tender.meta or {}).get("quote"),
                materials=(profile.extra or {}) if profile is not None else {},
                tech_params=(tender.meta or {}).get("tech_params"),
                export_check=(tender.meta or {}).get("export_check"),
            )
        )
        issues = repo.store_issues(session, tender.id, report.model_dump(mode="json"), section_map)
        tender.status = "ready"
        tender.meta = {
            **(tender.meta or {}),
            "can_export": report.can_export,
            "issue_stats": report.stats,
        }

        print(f"tender_id：{tender.id}")
        print(f"文件：{filename}  页数：{pages}  章节树：{doc_sections}")
        print(f"台账 {ex['facts']} / 评分 {ex['scores']} / 否决 {ex['rejects']} / 格式 {ex['formats']}")
        print(f"标书章节：{section_rows}  issues：{issues}")
        print("规则统计：", report.stats)
        print("可导出：", "是" if report.can_export else "否（有 blocker）")
    return 0


def cmd_migrate(_: argparse.Namespace) -> int:
    """按 Alembic 迁移把库升到最新（生产/已有数据用这个，别用 initdb --drop）。"""
    from alembic import command
    from alembic.config import Config

    root = Path(__file__).resolve().parent.parent
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "alembic"))
    command.upgrade(cfg, "head")
    print("迁移完成：head")
    return 0


def cmd_worker(_: argparse.Namespace) -> int:
    from app.services.worker import Worker

    worker = Worker()
    print(f"worker 启动：{worker.worker_id}（Ctrl+C 退出）")
    try:
        worker.run_forever()
    except KeyboardInterrupt:
        print("已停止")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    if not args.no_worker:
        from app.services.worker import start_background

        start_background()
        print("已启动内置 worker（--no-worker 可关闭）")
    print(f"API：http://127.0.0.1:{args.port}  文档：http://127.0.0.1:{args.port}/docs")
    uvicorn.run("app.main:app", host=args.host, port=args.port, log_level="info")
    return 0


def cmd_rules(_: argparse.Namespace) -> int:
    from app.rules.registry import all_rules

    print(f"{'id':<5} {'severity':<9} 标题")
    for r in all_rules():
        print(f"{r.id:<5} {r.severity:<9} {r.title}")
    print(f"共 {len(all_rules())} 条")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    from app.checks import run_checks
    from app.rules.context import CheckContext

    ctx = CheckContext.model_validate_json(Path(args.context).read_text(encoding="utf-8"))
    report = run_checks(ctx)

    for r in report.results:
        if r.state.value == "pass":
            continue
        loc = f"p{r.page}" if r.page else (f"§{r.section_id}" if r.section_id else "-")
        print(f"[{r.state.value:<11}] {r.rule_id} {loc:<6} {r.message}")
        if r.reason:
            print(f"{'':>16}原因：{r.reason}")
        if r.quote:
            print(f"{'':>16}证据：{r.quote}")
    print()
    print("统计：", report.stats)
    print("可导出：", "是" if report.can_export else "否（有 blocker）")
    return 0


def cmd_outline(args: argparse.Namespace) -> int:
    from app.outline import build_outline
    from app.outline.builder import ScoreItemBrief
    from app.outline.forms import FormItem
    from app.rules.context import FactView

    data = json.loads(Path(args.extract).read_text(encoding="utf-8"))
    forms = [FormItem(title=f["title"], page=f.get("page")) for f in data.get("formats", [])]
    facts = {
        f["fact_key"]: FactView(
            key=f["fact_key"], value=f["value"], unit=f.get("unit"), state=f["state"], page=f.get("page")
        )
        for f in data.get("facts", [])
    }
    scores = [
        ScoreItemBrief(
            id=s.get("seq", i + 1),
            kind=s.get("kind") or "score",
            factor=s["factor"],
            standard=s.get("standard", ""),
            max_score=float(s["max_score"]) if s.get("max_score") is not None else None,
            page=s.get("page"),
        )
        for i, s in enumerate(data.get("scores", []))
    ]

    result = build_outline(forms, scores, facts=facts)

    print(f"项目类型：{result.domain}")
    print(f"{'seq':>3} {'strategy':<9} {'字数':>4} {'评分数':>4}  标题")
    for s in result.sections:
        print(f"{s.seq:>3} {s.strategy:<9} {s.target_words:>4} {len(s.score_item_ids):>5}  {s.title[:44]}")
    print()
    print("统计：", {k: round(v, 4) if isinstance(v, float) else v for k, v in result.stats.items()})
    print(f"映射率：{result.mapping_rate():.1%}")

    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(result.model_dump_json(indent=2), encoding="utf-8")
        print(f"已写出：{out}")
    return 0


def cmd_gen(args: argparse.Namespace) -> int:
    from app.generation import write_all
    from app.llm.client import LLMClient
    from app.outline.dto import OutlineSection
    from app.rules.context import FactView

    cfg = get_settings()
    outline = json.loads(Path(args.outline).read_text(encoding="utf-8"))
    data = json.loads(Path(args.facts_from).read_text(encoding="utf-8"))

    facts = {
        f["fact_key"]: FactView(
            key=f["fact_key"], value=f["value"], unit=f.get("unit"), state=f["state"], page=f.get("page")
        )
        for f in data.get("facts", [])
    }
    factor_of = {s.get("seq", i + 1): s["factor"] for i, s in enumerate(data.get("scores", []))}
    sections = [OutlineSection.model_validate(s) for s in outline["sections"]]
    factors_by_section = {
        s.seq: [factor_of[i] for i in s.score_item_ids if i in factor_of] for s in sections
    }

    only = {int(x) for x in args.only.split(",")} if args.only else None
    llm = LLMClient(cfg)
    pages: dict[int, dict] | None = None
    tables: dict[int, dict] = {}
    if args.parse:
        parsed = json.loads(Path(args.parse).read_text(encoding="utf-8"))
        pages = {p["page_no"]: p for p in parsed.get("pages", [])}
        for p in parsed.get("pages", []):
            for t in p.get("tables", []):
                tables[t["index"]] = t

    def show(d):
        warn = f"  ⚠ {d.warnings[0][:40]}" if d.warnings else ""
        print(f"  [{d.status:<8}] §{d.seq:<2} {d.strategy:<9} {d.word_count:>5} 字  {d.title[:28]}{warn}")

    result = write_all(
        sections,
        facts,
        llm=llm,
        cfg=cfg,
        only=only,
        limit=args.limit,
        factors_by_section=factors_by_section,
        pages=pages,
        tables=tables,
        progress=show,
    )
    print()
    print("统计：", result.stats)

    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(result.model_dump_json(indent=2), encoding="utf-8")
        print(f"已写出：{out}")
    if args.show_text:
        for d in result.sections:
            if d.seq == int(args.show_text):
                print(f"\n—— §{d.seq} {d.title} ——\n{d.body[:1200]}")
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    from datetime import date

    from app.export import export_docx, verify_docx

    gen = json.loads(Path(args.gen).read_text(encoding="utf-8"))
    meta: dict[str, str] = {"date": date.today().isoformat()}
    if args.facts_from:
        facts = json.loads(Path(args.facts_from).read_text(encoding="utf-8")).get("facts", [])
        for f in facts:
            if f["fact_key"] in ("project_name", "project_code", "tenderer") and f.get("value"):
                meta[f["fact_key"]] = f["value"]

    toc_pages = None
    if args.toc:
        import tempfile

        from app.export.render import convert_to_pdf
        from app.export.soffice import locate_toc_pages

        out = Path(args.out)
        with tempfile.TemporaryDirectory(prefix="zhibiao_toc_") as tmp:
            draft = Path(tmp) / (out.stem + "_draft.docx")
            export_docx(gen, meta, draft, None)
            pdf = convert_to_pdf(draft, tmp)
            toc_pages = locate_toc_pages(pdf, gen)

    path = export_docx(gen, meta, args.out, toc_pages)
    info = verify_docx(path, gen)
    print(f"已导出：{path}")
    if toc_pages:
        print(f"目录页码：{toc_pages}")
    print("校验：", info)
    return 0 if info["ok"] else 1


def cmd_ai_probe(args: argparse.Namespace) -> int:
    """探第三方能力是否可用：向量模型 + 视觉/OCR 的印章判断。"""
    from app.llm.embed import Embedder, EmbedUnavailable, cosine
    from app.llm.vision import OCRClient, VisionUnavailable

    cfg = get_settings()
    key = f"{cfg.ai_api_key[:6]}…{cfg.ai_api_key[-4:]}" if len(cfg.ai_api_key) > 12 else "(空)"
    print(f"AI_BASE_URL={cfg.ai_base_url}\nAI_API_KEY={key}\nEMBED_MODEL={cfg.embed_model}")
    print(f"OCR_MODEL={cfg.ocr_model}  EMBED_THRESHOLD={cfg.embed_threshold}")

    embedder = Embedder(cfg)
    if not embedder.available:
        print("\n[向量] 未配置 AI_API_KEY，跳过")
    else:
        pairs = [
            ("投标报价的唯一性", "投标报价一览表及报价说明"),
            ("技术方案与实施计划", "售后服务承诺及响应时间"),
        ]
        try:
            vecs = embedder.encode([t for pair in pairs for t in pair])
            for i, (a, b) in enumerate(pairs):
                print(f"\n[向量] 「{a}」×「{b}」 cos={cosine(vecs[i * 2], vecs[i * 2 + 1]):.3f}")
        except EmbedUnavailable as exc:
            print(f"\n[向量] 不可用：{exc}")

    if not args.pdf:
        return 0
    ocr = OCRClient(cfg)
    if not ocr.available:
        print("\n[OCR] 未配置 AI_API_KEY，跳过")
        return 0

    import fitz

    with fitz.open(args.pdf) as doc:
        index = max(1, min(args.page, doc.page_count))
        page = doc[index - 1]
        png = page.get_pixmap(dpi=150).tobytes("png")
    print(f"\n[OCR] 送出第 {index} 页（{len(png) // 1024} KB）…")
    try:
        result = ocr.read_page(png)
    except VisionUnavailable as exc:
        print(f"[OCR] 不可用：{exc}")
        return 1
    print(f"[OCR] seal={result.seal}  字符数={len(result.text)}")
    print("—— 前 400 字 ——")
    print(result.text[:400])
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="zhibiao")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("parse", help="解析 PDF，输出章节树")
    sp.add_argument("pdf")
    sp.add_argument("--no-tables", action="store_true", help="跳过表格抽取（更快）")
    sp.add_argument("--out", help="把完整结果写成 JSON")
    sp.set_defaults(func=cmd_parse)

    si = sub.add_parser("initdb", help="按模型建表")
    si.add_argument("--drop", action="store_true", help="先删掉所有表再建（本地开发用，数据会清空）")
    si.set_defaults(func=cmd_initdb)

    su = sub.add_parser("user", help="管理本地账号（初始化管理员、重置密码）")
    usub = su.add_subparsers(dest="user_cmd", required=True)
    suc = usub.add_parser("create", help="创建账号")
    suc.add_argument("--username", required=True)
    suc.add_argument("--password", help="不传则交互输入")
    suc.add_argument("--display-name", default="")
    suc.add_argument("--role", default="admin", choices=["admin", "editor", "viewer"])
    suc.set_defaults(func=cmd_user)
    sul = usub.add_parser("list", help="列出账号")
    sul.set_defaults(func=cmd_user)
    sur = usub.add_parser("reset-password", help="重置指定账号密码")
    sur.add_argument("--username", required=True)
    sur.add_argument("--password", help="不传则交互输入")
    sur.set_defaults(func=cmd_user)

    sl = sub.add_parser("load", help="把各阶段 JSON 落库（parse/extract/outline/gen），并写入规则检查结果")
    sl.add_argument("--parse", required=True, help="parse 命令写出的 JSON")
    sl.add_argument("--extract", required=True, nargs="+", help="extract 命令写出的 JSON，可传多份按模块合并")
    sl.add_argument("--outline", required=True, help="outline 命令写出的 JSON")
    sl.add_argument("--gen", required=True, help="gen 命令写出的 JSON")
    sl.add_argument("--filename", help="台账里显示的文件名（默认取 parse 的 source）")
    sl.set_defaults(func=cmd_load)

    se = sub.add_parser("extract", help="解析 + 抽取台账")
    se.add_argument("pdf")
    se.add_argument("--modules", help="只跑指定模块，逗号分隔，如 basic,scoring")
    se.add_argument("--out", help="把结果写成 JSON")
    se.set_defaults(func=cmd_extract)

    sw = sub.add_parser("worker", help="启动任务 worker（循环领取并执行）")
    sw.set_defaults(func=cmd_worker)

    sm = sub.add_parser("migrate", help="Alembic 升级到最新版本（保留数据）")
    sm.set_defaults(func=cmd_migrate)

    sv = sub.add_parser("serve", help="启动 API（默认同时起一个内置 worker）")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8000)
    sv.add_argument("--no-worker", action="store_true", help="只起 API，worker 另外起")
    sv.set_defaults(func=cmd_serve)

    sr = sub.add_parser("rules", help="列出已注册的检查规则")
    sr.set_defaults(func=cmd_rules)

    sc = sub.add_parser("check", help="对一份上下文 JSON 跑规则检查")
    sc.add_argument("--context", required=True, help="CheckContext 的 JSON 文件")
    sc.set_defaults(func=cmd_check)

    so = sub.add_parser("outline", help="由抽取结果生成章节大纲")
    so.add_argument("--extract", required=True, help="extract 命令写出的 JSON")
    so.add_argument("--out", help="把大纲写成 JSON")
    so.set_defaults(func=cmd_outline)

    sg = sub.add_parser("gen", help="按大纲逐章生成正文")
    sg.add_argument("--outline", required=True, help="outline 命令写出的 JSON")
    sg.add_argument("--facts-from", required=True, help="提供台账的 extract JSON")
    sg.add_argument("--parse", help="解析结果 JSON（照录章取原文用）")
    sg.add_argument("--only", help="只写指定章节序号，逗号分隔，如 7 或 7,8")
    sg.add_argument("--limit", type=int, help="最多写几章")
    sg.add_argument("--show-text", help="打印指定章节的正文")
    sg.add_argument("--out", help="把生成结果写成 JSON")
    sg.set_defaults(func=cmd_gen)

    sx = sub.add_parser("export", help="把生成结果导出为 docx")
    sx.add_argument("--gen", required=True, help="gen 命令写出的 JSON")
    sx.add_argument("--facts-from", help="提供项目名称等封面目信息的 extract JSON")
    sx.add_argument("--out", required=True, help="输出 docx 路径")
    sx.add_argument("--toc", action="store_true", help="先渲染一遍定位页码，把页码写进目录（需要 Word 或 LibreOffice）")
    sx.set_defaults(func=cmd_export)

    sap = sub.add_parser("ai-probe", help="探第三方能力（向量模型 / OCR 印章判断）是否可用")
    sap.add_argument("--pdf", help="给一页 PDF 做 OCR 探针（不给就只测向量）")
    sap.add_argument("--page", type=int, default=1, help="送 OCR 的页码，从 1 开始")
    sap.set_defaults(func=cmd_ai_probe)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())

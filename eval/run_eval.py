"""离线规则评测：在 S1 成稿上逐个埋缺陷，看对应规则能不能报出来。

不调 LLM、不碰数据库；输入是 data/artifacts 下的 extract/outline/gen 三份 JSON。
每次运行会把基线、每个缺陷的命中情况和额外命中的规则写进 eval/reports/。
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.checks import run_checks
from app.checks.build import build_context
from app.config import PROJECT_ROOT
from app.rules.context import CheckContext, FactView

TENDER = "122fe1e3-2002-4b31-bc8d-f3cc00658faa"
ARTIFACTS = PROJECT_ROOT / "data" / "artifacts" / TENDER
OUT_DIR = PROJECT_ROOT / "eval" / "reports"


def load() -> CheckContext:
    extract = json.loads((ARTIFACTS / "extract.json").read_text(encoding="utf-8"))
    outline = json.loads((ARTIFACTS / "outline.json").read_text(encoding="utf-8"))
    gen = json.loads((ARTIFACTS / "gen.json").read_text(encoding="utf-8"))
    return build_context(extract, outline, gen)


def _section(ctx: CheckContext, index: int = 0):
    return ctx.sections[index]


def _replace_all(ctx: CheckContext, old: str, new: str) -> None:
    for sec in ctx.sections:
        sec.body = sec.body.replace(old, new)


def _drop_commitment(ctx: CheckContext) -> None:
    _replace_all(ctx, "承诺", "说明")
    for sec in ctx.sections:
        sec.title = sec.title.replace("承诺", "说明")
    # 标题被改掉后 R01 会额外报“缺承诺书”，这里清空必备清单，隔离出 R14
    ctx.required_sections.clear()


def _append(ctx: CheckContext, index: int, text: str) -> None:
    sec = _section(ctx, index)
    sec.body = (sec.body + "\n" + text).strip()


# 每个用例：id、目标规则、做了什么、函数
CASES = [
    ("D01", "R01", "在必备章节清单里加一个不存在的章节", lambda c: c.required_sections.append("不存在的必备章节XYZ")),
    (
        "D02",
        "R02",
        "把一章模型正文压到 10 字",
        lambda c: setattr(next(s for s in c.sections if s.strategy == "llm" and s.body), "body", "内容过短"),
    ),
    (
        "D03",
        "R04",
        "正文写另一个项目名称",
        lambda c: _append(c, 0, "项目名称：另一个完全不同的项目"),
    ),
    (
        "D04",
        "R05",
        "正文写错误项目编号",
        lambda c: _append(c, 0, "项目编号：WRONG-999"),
    ),
    (
        "D05",
        "R06",
        "两章投标人名称写成两家公司",
        lambda c: (
            _append(c, 0, "投标人名称：甲公司"),
            _append(c, 1, "投标人名称：乙公司"),
        ),
    ),
    (
        "D06",
        "R07",
        "大写十万、小写十二万",
        lambda c: _append(c, 0, "人民币（大写）壹拾万元整（小写）¥120000.00 元"),
    ),
    (
        "D07",
        "R08",
        "两处工期写成 100 天和 200 天",
        lambda c: (_append(c, 0, "工期 100 日历天。"), _append(c, 1, "工期 200 日历天。")),
    ),
    (
        "D08",
        "R09",
        "台账要求特级资质，正文没有任何资质响应",
        lambda c: (
            c.facts.__setitem__(
                "qualification_summary",
                FactView(key="qualification_summary", value="特级资质ABC"),
            ),
            [_replace_all(c, k, "") for k in ("总承包", "专业承包", "资质等级", "资质证书", "安全生产许可证")],
        ),
    ),
    ("D09", "R14", "全文删掉“承诺”", _drop_commitment),
    ("D10", "R24", "正文追加【待填写】", lambda c: _append(c, 0, "报价：【待填写】")),
]


def main() -> int:
    base = load()
    base_report = run_checks(base)
    base_must = {r.rule_id for r in base_report.results if r.state.value == "must_fix"}

    rows = []
    for case_id, rule_id, desc, mutate in CASES:
        ctx = base.model_copy(deep=True)
        mutate(ctx)
        report = run_checks(ctx)
        must = {r.rule_id for r in report.results if r.state.value == "must_fix"}
        hit = rule_id in must
        extra = sorted(must - base_must - {rule_id})
        evidence = next(
            (r.message for r in report.results if r.rule_id == rule_id and r.state.value == "must_fix"), ""
        )
        rows.append(
            {
                "id": case_id,
                "rule": rule_id,
                "desc": desc,
                "hit": hit,
                "extra_rules": extra,
                "evidence": evidence,
            }
        )

    recall = sum(1 for r in rows if r["hit"])
    false_positive_cases = sum(1 for r in rows if r["extra_rules"])
    payload = {
        "tender": TENDER,
        "date": date.today().isoformat(),
        "baseline": base_report.stats,
        "baseline_must_fix": sorted(base_must),
        "cases": rows,
        "recall": f"{recall}/{len(rows)}",
        "extra_rule_cases": false_positive_cases,
    }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "rules.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        f"# 规则评测 · {payload['date']}",
        "",
        f"- 样本：S1 `{TENDER}`",
        f"- 基线：{base_report.stats}",
        f"- 基线 must_fix：{'、'.join(sorted(base_must)) or '无'}",
        f"- 召回：**{recall}/{len(rows)}**",
        f"- 出现额外规则命中的用例：{false_positive_cases}",
        "",
        "| 用例 | 目标规则 | 埋入的缺陷 | 命中 | 额外命中 | 证据 |",
        "|---|---|---|---|---|---|",
    ]
    for row in rows:
        lines.append(
            f"| {row['id']} | {row['rule']} | {row['desc']} | {'✅' if row['hit'] else '❌'} | "
            f"{'、'.join(row['extra_rules']) or '—'} | {row['evidence'][:60]} |"
        )
    (OUT_DIR / "rules.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if recall == len(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())

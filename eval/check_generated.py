"""对生成结果跑 6 条确定性规则，看"成稿"离能交出去还差什么。

    uv run python eval/check_generated.py data/extract_s2.json data/outline_s2.json data/gen_s2.json
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.checks import run_checks  # noqa: E402
from app.outline.forms import FormItem, derive_required_forms  # noqa: E402
from app.rules.context import (  # noqa: E402
    CheckContext,
    FactView,
    ScoreItemView,
    SectionView,
)


def main(extract_path: str, outline_path: str, gen_path: str, extra_path: str | None = None) -> int:
    data = json.loads(Path(extract_path).read_text(encoding="utf-8"))
    # 抽取分了几次跑时，评分项/格式章可能在后一次结果里，单独传进来
    extra = json.loads(Path(extra_path).read_text(encoding="utf-8")) if extra_path else data
    outline = json.loads(Path(outline_path).read_text(encoding="utf-8"))
    gen = json.loads(Path(gen_path).read_text(encoding="utf-8"))

    bodies = {d["seq"]: d for d in gen["sections"]}
    sections = []
    for s in outline["sections"]:
        d = bodies.get(s["seq"])
        sections.append(
            SectionView(
                id=s["id"],
                seq=s["seq"],
                title=s["title"],
                body=(d or {}).get("body", ""),
                strategy=s["strategy"],
                target_words=s["target_words"],
                score_item_ids=s["score_item_ids"],
                word_count=(d or {}).get("word_count", 0),
                source_tag="quoted" if s["strategy"] == "quoted" else None,
            )
        )

    facts = {
        f["fact_key"]: FactView(
            key=f["fact_key"], value=f["value"], unit=f.get("unit"), state=f["state"], page=f.get("page")
        )
        for f in data["facts"]
    }
    required = [
        f.title
        for f in derive_required_forms([FormItem(title=x["title"], page=x.get("page")) for x in extra["formats"]])
    ]
    scores = [
        ScoreItemView(
            id=s.get("seq", i + 1),
            seq=s.get("seq", i + 1),
            factor=s["factor"],
            standard=s.get("standard", ""),
            max_score=s.get("max_score"),
            page=s.get("page"),
        )
        for i, s in enumerate(extra["scores"])
    ]

    report = run_checks(CheckContext(facts=facts, sections=sections, score_items=scores, required_sections=required))

    per_rule = Counter(r.rule_id for r in report.results if r.state.value != "pass")
    for r in report.results:
        if r.state.value == "pass":
            continue
        loc = f"§{r.section_id}" if r.section_id else "-"
        print(f"[{r.state.value:<12}] {r.rule_id} {loc:<6} {r.message[:56]}")
        if r.reason:
            print(f"{'':>18}原因：{r.reason}")
    print()
    print("按规则计数：", dict(per_rule))
    print("统计：", report.stats)
    print("可导出：", "是" if report.can_export else "否（有 blocker）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:5]))

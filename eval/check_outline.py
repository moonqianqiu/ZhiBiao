"""把大纲接上规则检查，验证"大纲生成完，R01/R03 就该是绿的"。

体检测试用：大纲章节还没写正文，R15/R16 因为没报价必然 unverifiable——
这不是失败，是"算不准就说算不准"。

    uv run python eval/check_outline.py data/extract_s2_fix.json data/outline_s2.json
"""

from __future__ import annotations

import json
import sys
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


def main(extract_path: str, outline_path: str) -> int:
    data = json.loads(Path(extract_path).read_text(encoding="utf-8"))
    outline = json.loads(Path(outline_path).read_text(encoding="utf-8"))

    facts = {
        f["fact_key"]: FactView(
            key=f["fact_key"], value=f["value"], unit=f.get("unit"), state=f["state"], page=f["page"]
        )
        for f in data["facts"]
    }
    required = [
        f.title
        for f in derive_required_forms([FormItem(title=x["title"], page=x.get("page")) for x in data["formats"]])
    ]
    sections = [
        SectionView(
            id=s["id"],
            seq=s["seq"],
            title=s["title"],
            strategy=s["strategy"],
            target_words=s["target_words"],
            score_item_ids=s["score_item_ids"],
        )
        for s in outline["sections"]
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
        for i, s in enumerate(data["scores"])
    ]

    report = run_checks(CheckContext(facts=facts, sections=sections, score_items=scores, required_sections=required))

    for r in report.results:
        loc = f"p{r.page}" if r.page else (f"§{r.section_id}" if r.section_id else "-")
        print(f"[{r.state.value:<12}] {r.rule_id} {loc:<6} {r.message[:60]}")
        if r.reason:
            print(f"{'':>18}原因：{r.reason}")
    print()
    print("统计：", report.stats)
    return 0 if report.can_export else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1], sys.argv[2]))

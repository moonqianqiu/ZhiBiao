"""用 S1 的抽取结果造一份"有病"的检查上下文，验证规则能抓出来。

不是产品代码，是 T04 的手工演示/回归素材：故意埋 5 个缺陷——
超限价、分项不符、占位符、自损表述、评分项未映射，外加缺章节。

    uv run python eval/build_demo_context.py
    uv run python -m app.cli check --context data/ctx_demo.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.outline.forms import FormItem, derive_required_forms  # noqa: E402
from app.rules.context import (  # noqa: E402
    CheckContext,
    FactView,
    PriceView,
    ScoreItemView,
    SectionView,
)


def main() -> int:
    data = json.loads((ROOT / "data" / "extract_s1.json").read_text(encoding="utf-8"))

    facts = {
        f["fact_key"]: FactView(
            key=f["fact_key"], value=f["value"], unit=f.get("unit"), state=f["state"], page=f["page"]
        )
        for f in data["facts"]
    }
    required = [
        f.title
        for f in derive_required_forms(
            [FormItem(title=x["title"], page=x["page"]) for x in data["formats"]]
        )
    ]

    sections = [
        SectionView(
            id=1,
            seq=1,
            title="投标函及投标函附录",
            body="我方投标总价为人民币 3,280,000 元，服务期 365 天。报价明细见分项报价表【待填写】。",
        ),
        SectionView(id=2, seq=2, title="法定代表人身份证明", body="姓名：张某某，职务：总经理。"),
        SectionView(id=3, seq=3, title="项目业绩", body="我公司无同类项目业绩，暂无相关证明材料。"),
        SectionView(
            id=4,
            seq=4,
            title="服务方案",
            body="按招标文件要求配置 12 名服务人员，实行三班倒，响应时间 30 分钟。",
            score_item_ids=[1],
        ),
    ]
    # 只映射第一条评分项，其余留给 R03 报出来
    score_items = [
        ScoreItemView(id=s["seq"], seq=s["seq"], factor=s["factor"], max_score=s["max_score"], page=s["page"])
        for s in data["scores"]
    ]

    ctx = CheckContext(
        facts=facts,
        sections=sections,
        score_items=score_items[:8],
        required_sections=required,
        price=PriceView(total="3280000", items=["2000000", "1100000"]),
    )

    out = ROOT / "data" / "ctx_demo.json"
    out.write_text(ctx.model_dump_json(indent=2), encoding="utf-8")
    print(f"已写出：{out}")
    print(f"章节 {len(sections)}  必备章节 {len(required)}  评分项 {len(ctx.score_items)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

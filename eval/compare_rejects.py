"""对比抽取结果与人工金标准，算否定条款的命中与分类准确率。

用法：
    uv run python eval/compare_rejects.py eval/gold/s1_rejects.json data/extract_s1_reject_v2.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def bigrams(text: str) -> set[str]:
    t = "".join(text.split())
    return {t[i : i + 2] for i in range(len(t) - 1)}


def similarity(a: str, b: str) -> float:
    x, y = bigrams(a), bigrams(b)
    if not x or not y:
        return 0.0
    return len(x & y) / len(x | y)


def best_match(gold: dict, items: list[dict]) -> tuple[dict | None, float]:
    same_page = [i for i in items if i.get("page") == gold["page"]]
    best, score = None, 0.0
    for item in same_page:
        s = similarity(gold["clause"], item.get("clause", ""))
        if s > score:
            best, score = item, s
    return best, score


def main(gold_path: str, pred_path: str) -> int:
    gold = json.loads(Path(gold_path).read_text(encoding="utf-8"))["items"]
    items = json.loads(Path(pred_path).read_text(encoding="utf-8"))["rejects"]

    hit = kind_ok = false_pos_in_gold = 0
    print(f"{'#':>2} {'页':>3} {'判定':<4} {'匹配':<6} {'相似度':>6}  说明")
    for g in gold:
        m, score = best_match(g, items)
        matched = m is not None and score >= 0.2
        expect = {"A": "reject", "B": "compliance", "C": None}[g["verdict"]]
        if g["verdict"] == "C":
            ok = not matched
        else:
            ok = matched and m.get("kind", "reject") == expect
        hit += int(matched)
        kind_ok += int(ok)
        print(
            f"{g['no']:>2} {g['page']:>3} {g['verdict']:<4} "
            f"{'是' if matched else '否':<6} {score:>6.2f}  {g['clause'][:34]}"
        )
        if not matched and g["verdict"] != "C":
            false_pos_in_gold += 1

    print()
    print(f"命中（页 + 表述相似）：{hit}/{len(gold)}")
    print(f"判定一致（含 A/B 分类）：{kind_ok}/{len(gold)}")
    print(f"抽取总数：{len(items)}（reject {sum(1 for i in items if i.get('kind','reject')=='reject')}"
          f" / compliance {sum(1 for i in items if i.get('kind')=='compliance')}）")
    print(f"金标准中 A/B 未命中：{false_pos_in_gold}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))

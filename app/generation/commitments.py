"""R14 承诺事项：模型写作强制清单 + 生成后确定性兜底。

R14 检查全文是否出现“承诺”以及投标有效期、履约担保、质量目标、工期、售后服务五个关键词。
模型写作可能漏写其中几项，这里提供统一的清单文案和最小兜底补写，生成链路与 AI 写作子 Agent 共用。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

KEYWORDS = ("投标有效期", "履约担保", "质量目标", "工期", "售后服务")

# 标题命中这些词视为“承诺/响应类”章节，适合承载承诺事项清单
CARRIER_TITLE_HINTS = (
    "投标文件",
    "承诺",
    "商务",
    "评审因素",
    "其他",
    "投标函",
    "响应函",
    "编制说明",
)

FALLBACK_WARNING = "已按承诺事项强制清单自动补全缺失条款"


def _plain(fact: Any) -> str:
    if fact is None:
        return ""
    if isinstance(fact, str):
        return fact.strip()
    if isinstance(fact, Mapping):
        if (fact.get("state") or "ok") != "ok":
            return ""
        value = str(fact.get("value") or "").strip()
        unit = str(fact.get("unit") or "").strip()
    else:
        if (getattr(fact, "state", "ok") or "ok") != "ok":
            return ""
        value = str(getattr(fact, "value", "") or "").strip()
        unit = str(getattr(fact, "unit", "") or "").strip()
    if value and unit and unit not in value:
        return f"{value} {unit}"
    return value


def extract_fact_values(extract: dict[str, Any]) -> dict[str, str]:
    """从读标 extract 里取 ok 状态的事实值，供 AI 写作子 Agent 使用。"""
    out: dict[str, str] = {}
    for item in extract.get("facts", []) or []:
        if not isinstance(item, dict):
            continue
        key = item.get("fact_key")
        if not key or (item.get("state") or "ok") != "ok":
            continue
        value = _plain(item)
        if value:
            out[str(key)] = value
    return out


def is_commitment_carrier(title: str, factors: Iterable[str] = ()) -> bool:
    """判断某章是否应写入承诺事项清单（标题或评审因素命中）。"""
    name = title or ""
    if any(hint in name for hint in CARRIER_TITLE_HINTS):
        return True
    joined = " ".join(str(x) for x in factors if x)
    if not joined:
        return False
    if any(word in joined for word in ("承诺", "商务", "投标函", "履约担保")):
        return True
    return sum(1 for key in KEYWORDS if key in joined) >= 2


def commitment_checklist(facts: Any = None) -> str:
    """模型写作提示词中的强制承诺清单。"""
    get = (lambda key: _plain((facts or {}).get(key))) if isinstance(facts, Mapping) else (lambda key: "")
    bid_validity = get("bid_validity") or "满足招标文件要求"
    duration = get("duration") or "满足招标文件要求"
    quality = get("quality_standard") or "满足招标文件规定的质量与验收标准"
    return (
        "【必须写明的承诺事项（强制清单）】\n"
        f"- 投标有效期：明确承诺投标有效期按“{bid_validity}”执行；\n"
        "- 履约担保：明确承诺按招标文件要求提交履约担保；\n"
        f"- 质量目标：明确承诺质量目标达到“{quality}”；\n"
        f"- 工期：明确承诺工期/服务期按“{duration}”执行；\n"
        "- 售后服务：明确承诺按招标文件及合同约定提供售后服务；\n"
        "以上五项必须逐项用明确条款句写进本章正文，不得省略，也不得只写“完全响应招标文件要求”。"
    )


def r14_needs_fallback(text: str) -> bool:
    """与 R14 规则口径一致：无“承诺”表述，或五个关键词缺三个及以上。"""
    if "承诺" not in text:
        return True
    missing = sum(1 for key in KEYWORDS if key not in text)
    return missing >= 3


def _clause(key: str, facts: Any) -> str:
    get = (lambda name: _plain((facts or {}).get(name))) if isinstance(facts, Mapping) else (lambda name: "")
    if key == "投标有效期":
        value = get("bid_validity")
        return f"投标有效期{('按“' + value + '”执行') if value else '满足招标文件要求'}"
    if key == "履约担保":
        return "按招标文件要求提交履约担保，履行相应担保义务"
    if key == "质量目标":
        value = get("quality_standard")
        return f"质量目标{('达到“' + value + '”') if value else '满足招标文件规定的质量与验收标准'}"
    if key == "工期":
        value = get("duration")
        return f"工期/服务期{('按“' + value + '”执行') if value else '满足招标文件要求'}"
    return "按招标文件及合同约定提供售后服务，确保响应及时、服务到位"


def ensure_commitment_clauses(text: str, facts: Any = None) -> tuple[str, bool]:
    """生成后确定性兜底：若 R14 口径不达标，就在正文末尾补一段标准承诺。返回 (正文, 是否补写)。"""
    if not r14_needs_fallback(text):
        return text, False
    missing = [key for key in KEYWORDS if key not in text]
    if missing:
        clauses = "；".join(_clause(key, facts) for key in missing)
        paragraph = f"我方郑重承诺如下：{clauses}。"
    else:
        paragraph = "我方对上述事项郑重作出承诺。"
    merged = f"{text.rstrip()}\n\n{paragraph}" if text.strip() else paragraph
    return merged, True
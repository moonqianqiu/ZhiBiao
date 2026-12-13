"""注册表：自动扫描 catalog/ 下的模块，不手工维护清单。

每个模块必须暴露一个名为 `rule` 的对象，且模块文件名以规则 id 开头
（如 r01_required_section.py 里是 id="R01"）。文件数必须等于规则数，
对不上就是有文件漏写 rule 或一个文件塞了多条规则——测试会卡住。
"""

from __future__ import annotations

import importlib
import pkgutil

from app.rules import catalog
from app.rules.base import Rule

_CACHE: list[Rule] | None = None


def discover() -> list[Rule]:
    rules: list[Rule] = []
    for mod_info in pkgutil.iter_modules(catalog.__path__):
        if mod_info.name.startswith("_"):
            continue
        module = importlib.import_module(f"{catalog.__name__}.{mod_info.name}")
        rule = getattr(module, "rule", None)
        if rule is None:
            raise RuntimeError(f"{mod_info.name} 没有暴露 rule 对象")
        if not mod_info.name.startswith(rule.id.lower()):
            raise RuntimeError(f"{mod_info.name} 的文件名应以 {rule.id.lower()} 开头")
        rules.append(rule)
    return sorted(rules, key=lambda r: r.id)


def all_rules() -> list[Rule]:
    global _CACHE
    if _CACHE is None:
        _CACHE = discover()
        ids = [r.id for r in _CACHE]
        if len(ids) != len(set(ids)):
            raise RuntimeError(f"规则 id 重复：{ids}")
    return _CACHE


def get(rule_id: str) -> Rule:
    for r in all_rules():
        if r.id == rule_id:
            return r
    raise KeyError(rule_id)

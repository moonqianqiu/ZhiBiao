from __future__ import annotations

import importlib
import inspect
import pkgutil

from app.rules import catalog
from app.rules.registry import all_rules


def test_every_catalog_file_registers_exactly_one_rule() -> None:
    files = [m.name for m in pkgutil.iter_modules(catalog.__path__) if not m.name.startswith("_")]
    rules = all_rules()
    assert len(files) == len(rules), f"文件 {files} 与规则数 {len(rules)} 不匹配"


def test_rule_ids_unique_and_sorted() -> None:
    ids = [r.id for r in all_rules()]
    assert ids == sorted(ids)
    assert len(ids) == len(set(ids))


def test_rules_do_not_import_llm_or_db() -> None:
    for rule in all_rules():
        module = importlib.import_module(type(rule).__module__)
        module_src = inspect.getsource(module)
        for banned in ("app.llm", "app.core.db", "openai", "sqlalchemy"):
            assert banned not in module_src, f"{rule.id} 违反了规则层禁依赖：{banned}"

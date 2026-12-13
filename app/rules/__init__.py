"""规则层：只读上下文，纯函数判定，不许调 LLM / 查库 / 读文件。"""

from app.rules.base import Rule, RuleResult, State

__all__ = ["Rule", "RuleResult", "State"]

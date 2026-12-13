"""大纲层：把台账/评分项/格式要求变成章节骨架。

确定性优先：同一个抽取结果，跑两次必须逐字节一致（不调模型、不依赖字典序以外的东西）。
"""

from app.outline.builder import build_outline
from app.outline.dto import OutlineResult, OutlineSection

__all__ = ["OutlineResult", "OutlineSection", "build_outline"]

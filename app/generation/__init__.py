"""生成层：把大纲章节写成正文。"""

from app.generation.dto import GenerateResult, SectionDraft
from app.generation.writer import write_all, write_section

__all__ = ["GenerateResult", "SectionDraft", "write_all", "write_section"]

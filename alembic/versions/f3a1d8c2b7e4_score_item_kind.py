"""score_items 加 kind：评分 / 否决 / 规则

Revision ID: f3a1d8c2b7e4
Revises: e7b2c9a1d4f6
Create Date: 2026-12-16
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "f3a1d8c2b7e4"
down_revision = "e7b2c9a1d4f6"
branch_labels = None
depends_on = None

# 与 app/rules/scoring.py::NOT_RESPONDABLE 里偏“程序说明”的词对齐；否决类（串通投标、公平竞争…）不进这里
_RULE_PATTERN = (
    "投标人得分|评分分值计算|推荐中标候选人|评分方法|评标程序|评审程序|评标办法|"
    "见评标办法前附表|其他要求|其他部分|其他评分因素"
)


def upgrade() -> None:
    op.add_column(
        "score_items",
        sa.Column("kind", sa.Text(), nullable=False, server_default="score"),
    )
    # 存量行回填：有分值 → score；无分值且是程序说明 → rule；其余无分值 → veto
    op.execute(
        f"""
        UPDATE score_items SET kind = CASE
            WHEN max_score IS NOT NULL THEN 'score'
            WHEN factor ~ '{_RULE_PATTERN}' THEN 'rule'
            ELSE 'veto'
        END
        """
    )


def downgrade() -> None:
    op.drop_column("score_items", "kind")
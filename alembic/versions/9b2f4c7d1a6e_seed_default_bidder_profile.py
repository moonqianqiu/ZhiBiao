"""seed builtin default bidder profile

Revision ID: 9b2f4c7d1a6e
Revises: f4a6c8d0e2b1
Create Date: 2026-12-23
"""
from __future__ import annotations

from alembic import op

revision = "9b2f4c7d1a6e"
down_revision = "f4a6c8d0e2b1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 内置默认资料固定为 id=1：全新库也要先占住这个 id，避免用户创建的第一份普通资料
    # 被序列分配成 1 后误认成默认资料。
    op.execute(
        "INSERT INTO bidder_profiles ("
        "id, name, company_name, credit_code, legal_rep, address, "
        "bank_name, bank_account, phone, email, extra"
        ") SELECT 1, '默认投标人资料', '', '', '', '', '', '', '', '', '{}'::jsonb "
        "WHERE NOT EXISTS (SELECT 1 FROM bidder_profiles WHERE id = 1)"
    )
    # 手工指定 id=1 不会推进序列；对齐到当前最大 id，保证下一份普通资料从 2 开始。
    op.execute(
        "SELECT setval(COALESCE(pg_get_serial_sequence('bidder_profiles', 'id'), 'bidder_profiles_id_seq'), "
        "GREATEST(COALESCE((SELECT MAX(id) FROM bidder_profiles), 1), 1), true)"
    )


def downgrade() -> None:
    # 默认资料可能已被用户填写内容，降级时不删除，避免丢失业务数据。
    pass
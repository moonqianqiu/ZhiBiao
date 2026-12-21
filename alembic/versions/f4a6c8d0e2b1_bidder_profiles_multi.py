"""bidder_profiles: 多份资料（名称/归属）；tenders: 绑定使用的投标人资料

Revision ID: f4a6c8d0e2b1
Revises: e1b7c3d9f2a4
Create Date: 2026-12-21
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "f4a6c8d0e2b1"
down_revision = "e1b7c3d9f2a4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "bidder_profiles",
        sa.Column("name", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column(
        "bidder_profiles",
        sa.Column("owner_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_bidder_profiles_owner_id_users",
        "bidder_profiles",
        "users",
        ["owner_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_bidder_profiles_owner_id", "bidder_profiles", ["owner_id"])

    op.add_column(
        "tenders",
        sa.Column("bidder_profile_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_tenders_bidder_profile_id_bidder_profiles",
        "tenders",
        "bidder_profiles",
        ["bidder_profile_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_tenders_bidder_profile_id", "tenders", ["bidder_profile_id"])

    # 现有唯一一份资料命名为公司名（没有则默认名），归属首个管理员；
    # 现有项目默认绑定这份资料，行为与升级前一致。
    op.execute(
        "UPDATE bidder_profiles SET name = COALESCE(NULLIF(company_name, ''), '默认投标人资料') WHERE name = '' OR name IS NULL"
    )
    op.execute(
        "UPDATE bidder_profiles SET owner_id = (SELECT id FROM users WHERE role = 'admin' ORDER BY created_at ASC LIMIT 1) WHERE owner_id IS NULL"
    )
    op.execute(
        "UPDATE tenders SET bidder_profile_id = (SELECT id FROM bidder_profiles ORDER BY id ASC LIMIT 1) WHERE bidder_profile_id IS NULL"
    )
    # 历史资料是手工指定 id=1 写入的，序列没有推进；这里对齐到当前最大 id，
    # 否则新建第二份资料会主键冲突。
    op.execute(
        "SELECT setval(COALESCE(pg_get_serial_sequence('bidder_profiles', 'id'), 'bidder_profiles_id_seq'), "
        "GREATEST(COALESCE((SELECT MAX(id) FROM bidder_profiles), 1), 1), "
        "EXISTS(SELECT 1 FROM bidder_profiles))"
    )


def downgrade() -> None:
    op.drop_index("ix_tenders_bidder_profile_id", table_name="tenders")
    op.drop_constraint("fk_tenders_bidder_profile_id_bidder_profiles", "tenders", type_="foreignkey")
    op.drop_column("tenders", "bidder_profile_id")
    op.drop_index("ix_bidder_profiles_owner_id", table_name="bidder_profiles")
    op.drop_constraint("fk_bidder_profiles_owner_id_users", "bidder_profiles", type_="foreignkey")
    op.drop_column("bidder_profiles", "owner_id")
    op.drop_column("bidder_profiles", "name")
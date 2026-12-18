"""bidder profile extra fields

Revision ID: a7c4e2d91b03
Revises: f3a1d8c2b7e4
Create Date: 2026-12-18 14:00:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = 'a7c4e2d91b03'
down_revision: str | None = 'f3a1d8c2b7e4'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW_COLUMNS = (
    'company_type',
    'registered_capital',
    'established_at',
    'business_scope',
    'small_enterprise_type',
    'qualification',
    'qualification_no',
    'qualification_expiry',
    'safety_cert_no',
    'safety_cert_expiry',
    'iso_cert',
    'postal_code',
    'bank_branch_no',
    'office_address',
    'authorized_rep',
    'contact_person',
)


def upgrade() -> None:
    for name in NEW_COLUMNS:
        op.add_column(
            'bidder_profiles',
            sa.Column(name, sa.Text(), nullable=False, server_default=''),
        )


def downgrade() -> None:
    for name in reversed(NEW_COLUMNS):
        op.drop_column('bidder_profiles', name)
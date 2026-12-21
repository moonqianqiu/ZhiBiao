"""扩充投标人资料字段以及业绩/人员底稿字段。"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "e1b7c3d9f2a4"
down_revision = "d9e4c2b7f1a3"
branch_labels = None
depends_on = None

PROFILE_COLUMNS = (
    "company_name_en",
    "business_term",
    "registration_authority",
    "company_website",
    "fax",
    "bidder_role",
    "legal_rep_id_no",
    "legal_rep_phone",
    "office_postal_code",
    "qualification_authority",
    "qualification_issue_date",
    "iso_cert_no",
    "iso_cert_expiry",
    "credit_rating",
    "tax_credit_level",
    "social_insurance_count",
    "no_major_violation",
    "bank_address",
    "basic_account_license_no",
    "authorized_rep_title",
    "authorized_rep_phone",
    "authorization_valid_until",
    "contact_department",
    "contact_title",
    "audit_report_note",
    "debt_ratio",
    "bank_credit_line",
    "credit_proof_note",
    "product_brand",
    "product_model",
    "product_origin",
    "executive_standard",
    "production_license_no",
    "inspection_report_no",
    "warranty_period",
    "supply_cycle",
    "capacity_note",
    "local_service_address",
    "local_service_phone",
    "after_sales_count",
)


def upgrade() -> None:
    for name in PROFILE_COLUMNS:
        op.add_column(
            "bidder_profiles",
            sa.Column(name, sa.Text(), nullable=True, server_default=""),
        )


def downgrade() -> None:
    for name in reversed(PROFILE_COLUMNS):
        op.drop_column("bidder_profiles", name)
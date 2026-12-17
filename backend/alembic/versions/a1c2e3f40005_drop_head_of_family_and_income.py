"""Drop head of family and annual income from farmers.

The Directorate decided the feature is not required. This removes the seven columns that
d9e0f1a2b3c4 added (and 4893a5253c12 later retyped), and the index on the head's blind
index. The stored values are deleted with them and are not recoverable except from a
database backup taken before this ran.

Income-proof documents already uploaded stay on the uploads volume: nothing references
them any more, but this migration does not touch files.

Revision ID: a1c2e3f40005
Revises: a1c2e3f40004
Create Date: 2026-12-17 22:30:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = 'a1c2e3f40005'
down_revision = 'a1c2e3f40004'
branch_labels = None
depends_on = None

_COLUMNS = ("income_proof_path", "household_income_annual", "individual_income_annual",
            "head_aadhaar_hash", "head_aadhaar_last4", "head_relation", "head_name")


def upgrade() -> None:
    # IF EXISTS throughout, so a database that never had the feature (or had it partly
    # removed by hand) still upgrades cleanly.
    op.execute("DROP INDEX IF EXISTS ix_farmers_head_aadhaar_hash")
    for col in _COLUMNS:
        op.execute(f"ALTER TABLE farmers DROP COLUMN IF EXISTS {col}")


def downgrade() -> None:
    # Restores the shape only. Every column comes back empty and nullable -- the head
    # columns were NOT NULL before, but there is nothing to fill them with.
    op.add_column("farmers", sa.Column("head_name", sa.String(length=160), nullable=True))
    op.add_column("farmers", sa.Column("head_relation", sa.String(length=20), nullable=True))
    op.add_column("farmers", sa.Column("head_aadhaar_last4", sa.String(length=4), nullable=True))
    op.add_column("farmers", sa.Column("head_aadhaar_hash", sa.String(length=64), nullable=True))
    op.add_column("farmers", sa.Column("individual_income_annual",
                                       sa.Numeric(precision=14, scale=2), nullable=True))
    op.add_column("farmers", sa.Column("household_income_annual",
                                       sa.Numeric(precision=14, scale=2), nullable=True))
    op.add_column("farmers", sa.Column("income_proof_path", sa.String(length=500), nullable=True))
    op.create_index("ix_farmers_head_aadhaar_hash", "farmers", ["head_aadhaar_hash"])

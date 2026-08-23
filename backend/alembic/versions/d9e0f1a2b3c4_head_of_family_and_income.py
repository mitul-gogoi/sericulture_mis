"""Head of family (name / relation / Aadhaar blind index) + annual income fields.

Why: "how many families are enrolled" was unanswerable — the only family data was two
integer counts, with nothing to group farmers by. Farmers sharing a head_aadhaar_hash are
one household, so families = COUNT(DISTINCT head_aadhaar_hash).

Only the blind index and last 4 of the head's Aadhaar are stored, never a reversible copy:
the head is a third party who was not present at registration.

Backfill treats every existing farmer as their own head (relation 'Self', head fields copied
from their own name and Aadhaar). That is deliberately a starting point, not a claim — the
District Admin corrects it from Edit Farmer. A farmer whose own aadhaar_hash is NULL (a legacy
row the Phase AQ migration skipped) keeps NULL head hash and is reported, not crashed on.

Revision ID: d9e0f1a2b3c4
Revises: c8d9e0f1a2b3
"""
import sqlalchemy as sa
from alembic import op

revision = "d9e0f1a2b3c4"
down_revision = "c8d9e0f1a2b3"
branch_labels = None
depends_on = None

# Head name/relation/hash become NOT NULL after backfill; last4 stays nullable because a
# legacy farmer with no Aadhaar on record has no last 4 to copy.
_NOT_NULL = ("head_name", "head_relation", "head_aadhaar_hash")


def upgrade() -> None:
    op.add_column("farmers", sa.Column("head_name", sa.String(length=160), nullable=True))
    op.add_column("farmers", sa.Column("head_relation", sa.String(length=20), nullable=True))
    op.add_column("farmers", sa.Column("head_aadhaar_last4", sa.String(length=4), nullable=True))
    op.add_column("farmers", sa.Column("head_aadhaar_hash", sa.String(length=64), nullable=True))
    op.add_column("farmers", sa.Column("individual_income_annual", sa.Float(), nullable=True))
    op.add_column("farmers", sa.Column("household_income_annual", sa.Float(), nullable=True))
    op.add_column("farmers", sa.Column("income_proof_path", sa.String(length=500), nullable=True))
    op.create_index("ix_farmers_head_aadhaar_hash", "farmers", ["head_aadhaar_hash"])

    bind = op.get_bind()
    # trim() collapses the double space left when middle_name is NULL.
    bind.execute(sa.text("""
        UPDATE farmers SET
            head_name = trim(regexp_replace(
                concat_ws(' ', first_name, middle_name, last_name), '\\s+', ' ', 'g')),
            head_relation = 'Self',
            head_aadhaar_last4 = aadhaar_last4,
            head_aadhaar_hash = aadhaar_hash
    """))

    # A farmer with no Aadhaar on record cannot be given a head hash, and NOT NULL would
    # fail on them. Report rather than silently dropping the constraint for everyone.
    orphans = bind.execute(sa.text(
        "SELECT count(*) FROM farmers WHERE head_aadhaar_hash IS NULL")).scalar() or 0
    total = bind.execute(sa.text("SELECT count(*) FROM farmers")).scalar() or 0
    print(f"  head-of-family backfill: {total - orphans}/{total} farmers linked to a head")
    if orphans:
        print(f"  WARNING: {orphans} farmer(s) have no Aadhaar on record, so no head hash "
              f"could be derived. Leaving the three head columns nullable so the migration "
              f"does not fail; fill them in from Edit Farmer, then tighten if wanted.")
        return

    for col in _NOT_NULL:
        op.alter_column("farmers", col, nullable=False)


def downgrade() -> None:
    op.drop_index("ix_farmers_head_aadhaar_hash", table_name="farmers")
    for col in ("income_proof_path", "household_income_annual", "individual_income_annual",
                "head_aadhaar_hash", "head_aadhaar_last4", "head_relation", "head_name"):
        op.drop_column("farmers", col)

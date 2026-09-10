"""Declared dormancy: a FIG or solo farmer states it is not producing for a fixed window, and
stops being counted as Pending for those months.

Part D of the crop-cycle work. Nothing to backfill.

Revision ID: a1c2e3f40003
Revises: a1c2e3f40002
Create Date: 2026-09-10 10:00:00.000000

"""
from alembic import op
import sqlalchemy as sa
import sqlmodel


revision = 'a1c2e3f40003'
down_revision = 'a1c2e3f40002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "submission_pauses",
        sa.Column("id", sqlmodel.sql.sqltypes.AutoString(), primary_key=True),
        sa.Column("owner_type", sqlmodel.sql.sqltypes.AutoString(length=10), nullable=False),
        sa.Column("owner_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("district_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("from_month", sqlmodel.sql.sqltypes.AutoString(length=7), nullable=False),
        sa.Column("to_month", sqlmodel.sql.sqltypes.AutoString(length=7), nullable=False),
        sa.Column("reason_code", sqlmodel.sql.sqltypes.AutoString(length=30), nullable=False),
        sa.Column("remarks", sa.Text(), nullable=True),
        sa.Column("declared_by_user_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("declared_at", sa.DateTime(), nullable=False),
        sa.Column("cancelled_by_user_id", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(), nullable=True),
        sa.Column("cancel_reason", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["district_id"], ["districts.id"]),
        sa.ForeignKeyConstraint(["declared_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["cancelled_by_user_id"], ["users.id"]),
    )
    for col in ("owner_type", "owner_id", "district_id", "from_month", "to_month"):
        op.create_index(f"ix_submission_pauses_{col}", "submission_pauses", [col])
    op.create_index("ix_submission_pauses_owner", "submission_pauses", ["owner_type", "owner_id"])
    op.create_index("ix_submission_pauses_window", "submission_pauses", ["from_month", "to_month"])


def downgrade() -> None:
    op.drop_index("ix_submission_pauses_window", table_name="submission_pauses")
    op.drop_index("ix_submission_pauses_owner", table_name="submission_pauses")
    for col in ("owner_type", "owner_id", "district_id", "from_month", "to_month"):
        op.drop_index(f"ix_submission_pauses_{col}", table_name="submission_pauses")
    op.drop_table("submission_pauses")

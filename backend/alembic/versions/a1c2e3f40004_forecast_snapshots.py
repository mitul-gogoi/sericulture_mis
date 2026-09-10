"""Forecast accuracy history: what each crop was expected to yield, as of a given day.

Cheap to start now, impossible to backfill -- once a crop is harvested, what anyone believed
about it eight weeks earlier is gone unless it was recorded at the time.

Revision ID: a1c2e3f40004
Revises: a1c2e3f40003
Create Date: 2026-09-10 10:30:00.000000

"""
from alembic import op
import sqlalchemy as sa
import sqlmodel


revision = 'a1c2e3f40004'
down_revision = 'a1c2e3f40003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "forecast_snapshots",
        sa.Column("id", sqlmodel.sql.sqltypes.AutoString(), primary_key=True),
        sa.Column("taken_on", sa.Date(), nullable=False),
        sa.Column("crop_lot_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("expected_harvest_date", sa.Date(), nullable=True),
        sa.Column("expected_output_qty", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("input_qty", sa.Float(), nullable=True),
        sa.Column("status", sqlmodel.sql.sqltypes.AutoString(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["crop_lot_id"], ["crop_lots.id"]),
        sa.UniqueConstraint("crop_lot_id", "taken_on"),
    )
    op.create_index("ix_forecast_snapshots_taken_on", "forecast_snapshots", ["taken_on"])
    op.create_index("ix_forecast_snapshots_crop_lot_id", "forecast_snapshots", ["crop_lot_id"])


def downgrade() -> None:
    op.drop_index("ix_forecast_snapshots_crop_lot_id", table_name="forecast_snapshots")
    op.drop_index("ix_forecast_snapshots_taken_on", table_name="forecast_snapshots")
    op.drop_table("forecast_snapshots")

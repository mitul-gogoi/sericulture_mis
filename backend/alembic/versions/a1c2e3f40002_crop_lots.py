"""Crop lots: one farmer's output from one crop of one activity, stable across the months
it spans.

Part B of the crop-cycle work. Adds crop_lots plus the three nullable linking columns:
  yields.crop_lot_id, yields.harvest_date, yield_input_entries.crop_lot_id

yield_input_entries.crop_lot_id is the one that fixes the Yield View's Expected column --
attributing consumed input to the same crop as the output it produces, instead of to whichever
calendar month it happened to fall in.

Every column added here is nullable and there is nothing to backfill: production has zero
yields, and rows written before crop lots existed genuinely have no crop.

Revision ID: a1c2e3f40002
Revises: a1c2e3f40001
Create Date: 2026-09-10 09:30:00.000000

"""
from alembic import op
import sqlalchemy as sa
import sqlmodel


revision = 'a1c2e3f40002'
down_revision = 'a1c2e3f40001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "crop_lots",
        sa.Column("id", sqlmodel.sql.sqltypes.AutoString(), primary_key=True),
        sa.Column("lot_code", sqlmodel.sql.sqltypes.AutoString(length=30), nullable=False),
        sa.Column("farmer_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("fig_id", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("silk_type_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("activity_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("crop_season_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("crop_year", sa.Integer(), nullable=False),
        sa.Column("land_id", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("district_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("seri_circle_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("input_qty", sa.Float(), nullable=True),
        sa.Column("input_product_id", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("expected_harvest_date", sa.Date(), nullable=True),
        sa.Column("expected_output_qty", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("status", sqlmodel.sql.sqltypes.AutoString(length=20), nullable=False,
                  server_default="PLANNED"),
        sa.Column("closed_at", sa.DateTime(), nullable=True),
        sa.Column("remarks", sa.Text(), nullable=True),
        sa.Column("created_by_user_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["farmer_id"], ["farmers.id"]),
        sa.ForeignKeyConstraint(["fig_id"], ["figs.id"]),
        sa.ForeignKeyConstraint(["silk_type_id"], ["silk_types.id"]),
        sa.ForeignKeyConstraint(["activity_id"], ["activities.id"]),
        sa.ForeignKeyConstraint(["crop_season_id"], ["crop_seasons.id"]),
        sa.ForeignKeyConstraint(["land_id"], ["lands.id"]),
        sa.ForeignKeyConstraint(["district_id"], ["districts.id"]),
        sa.ForeignKeyConstraint(["seri_circle_id"], ["sericulture_circles.id"]),
        sa.ForeignKeyConstraint(["input_product_id"], ["products.id"]),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"]),
        # The stable-lot-number guarantee: a second lot for the same farmer, activity and
        # crop cannot exist, so the number cannot change month to month within one crop.
        sa.UniqueConstraint("farmer_id", "activity_id", "crop_season_id", "crop_year"),
    )
    op.create_index("ix_crop_lots_lot_code", "crop_lots", ["lot_code"], unique=True)
    for col in ("farmer_id", "fig_id", "silk_type_id", "activity_id", "crop_season_id",
                "crop_year", "district_id", "seri_circle_id"):
        op.create_index(f"ix_crop_lots_{col}", "crop_lots", [col])
    op.create_index("ix_crop_lots_district_status", "crop_lots", ["district_id", "status"])

    op.add_column("yields", sa.Column("crop_lot_id", sqlmodel.sql.sqltypes.AutoString(), nullable=True))
    op.add_column("yields", sa.Column("harvest_date", sa.Date(), nullable=True))
    op.create_foreign_key("fk_yields_crop_lot_id", "yields", "crop_lots", ["crop_lot_id"], ["id"])
    op.create_index("ix_yields_crop_lot_id", "yields", ["crop_lot_id"])

    op.add_column("yield_input_entries",
                  sa.Column("crop_lot_id", sqlmodel.sql.sqltypes.AutoString(), nullable=True))
    op.create_foreign_key("fk_yield_input_entries_crop_lot_id", "yield_input_entries",
                          "crop_lots", ["crop_lot_id"], ["id"])
    op.create_index("ix_yield_input_entries_crop_lot_id", "yield_input_entries", ["crop_lot_id"])


def downgrade() -> None:
    op.drop_index("ix_yield_input_entries_crop_lot_id", table_name="yield_input_entries")
    op.drop_constraint("fk_yield_input_entries_crop_lot_id", "yield_input_entries", type_="foreignkey")
    op.drop_column("yield_input_entries", "crop_lot_id")

    op.drop_index("ix_yields_crop_lot_id", table_name="yields")
    op.drop_constraint("fk_yields_crop_lot_id", "yields", type_="foreignkey")
    op.drop_column("yields", "harvest_date")
    op.drop_column("yields", "crop_lot_id")

    op.drop_index("ix_crop_lots_district_status", table_name="crop_lots")
    for col in ("farmer_id", "fig_id", "silk_type_id", "activity_id", "crop_season_id",
                "crop_year", "district_id", "seri_circle_id"):
        op.drop_index(f"ix_crop_lots_{col}", table_name="crop_lots")
    op.drop_index("ix_crop_lots_lot_code", table_name="crop_lots")
    op.drop_table("crop_lots")

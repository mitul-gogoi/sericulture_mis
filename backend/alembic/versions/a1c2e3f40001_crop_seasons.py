"""Crop seasons: the per-silk-type crop calendar (Muga's Jethua, Aherua, ...).

Part A of the crop-cycle work. Sericulture runs on crops, not calendar months; this table is
the vocabulary a CropLot needs so one crop can span the months it actually occupies instead of
being split by the reporting boundary.

Pure addition, nothing to backfill.

Revision ID: a1c2e3f40001
Revises: 4893a5253c12
Create Date: 2026-09-10 09:00:00.000000

"""
from alembic import op
import sqlalchemy as sa
import sqlmodel


revision = 'a1c2e3f40001'
down_revision = '4893a5253c12'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "crop_seasons",
        sa.Column("id", sqlmodel.sql.sqltypes.AutoString(), primary_key=True),
        sa.Column("silk_type_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("season_name", sqlmodel.sql.sqltypes.AutoString(length=60), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("typical_start_month", sa.Integer(), nullable=True),
        sa.Column("typical_end_month", sa.Integer(), nullable=True),
        sa.Column("typical_cycle_days", sa.Integer(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["silk_type_id"], ["silk_types.id"]),
        sa.UniqueConstraint("silk_type_id", "season_name"),
    )
    op.create_index("ix_crop_seasons_silk_type_id", "crop_seasons", ["silk_type_id"])


def downgrade() -> None:
    op.drop_index("ix_crop_seasons_silk_type_id", table_name="crop_seasons")
    op.drop_table("crop_seasons")

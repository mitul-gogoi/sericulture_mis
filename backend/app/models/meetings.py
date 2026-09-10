"""Meeting, attendance, yield/byproduct/input production records, and stock snapshots."""
from datetime import datetime, date
from decimal import Decimal
from typing import Optional, List
from sqlmodel import SQLModel, Field, Column, JSON
from sqlalchemy import UniqueConstraint, Index, Text
from ._common import _uuid, _now

__all__ = [
    "Meeting", "Attendance", "Yield_", "ByproductEntry", "YieldInputEntry", "Stock", "MeetingCorrection",
    "FarmerSubmission", "FarmerSubmissionCorrection", "FarmerDraftEntry", "CropLot",
    "SubmissionPause", "ForecastSnapshot",
]


class Meeting(SQLModel, table=True):
    __tablename__ = "meetings"
    id: str = Field(default_factory=_uuid, primary_key=True)
    fig_id: str = Field(foreign_key="figs.id", index=True)
    meeting_title: str = Field(max_length=200)
    meeting_date: date
    meeting_time: Optional[str] = Field(default=None, max_length=10)
    meeting_venue: str = Field(max_length=200)
    meeting_details: Optional[str] = Field(default=None, sa_column=Column(Text))
    minutes_path: Optional[str] = Field(default=None, max_length=500)
    next_meeting_date: Optional[date] = None
    meeting_month: str = Field(max_length=7, index=True)  # YYYY-MM
    submission_status: str = Field(default="Submitted", max_length=20)
    submitted_at: datetime = Field(default_factory=_now)
    created_at: datetime = Field(default_factory=_now)
    __table_args__ = (UniqueConstraint("fig_id", "meeting_month"),)


class Attendance(SQLModel, table=True):
    __tablename__ = "attendance"
    id: str = Field(default_factory=_uuid, primary_key=True)
    meeting_id: str = Field(foreign_key="meetings.id", index=True)
    fig_id: Optional[str] = Field(default=None, foreign_key="figs.id")
    farmer_id: str = Field(foreign_key="farmers.id")
    is_present: bool = True
    created_at: datetime = Field(default_factory=_now)


class Yield_(SQLModel, table=True):
    __tablename__ = "yields"
    id: str = Field(default_factory=_uuid, primary_key=True)
    fig_id: Optional[str] = Field(default=None, foreign_key="figs.id", index=True)
    farmer_id: str = Field(foreign_key="farmers.id", index=True)
    stap_id: str = Field(foreign_key="silk_type_activity_products.id", index=True)
    activity_id: Optional[str] = Field(default=None, foreign_key="activities.id", index=True)
    product_id: Optional[str] = Field(default=None, foreign_key="products.id", index=True)
    meeting_id: Optional[str] = Field(default=None, foreign_key="meetings.id")
    farmer_submission_id: Optional[str] = Field(default=None, foreign_key="farmer_submissions.id")
    # Which crop this row belongs to. Nullable: a silk type with no crop seasons configured
    # yet has no lot to attach to, and every row written before crop lots existed has none.
    crop_lot_id: Optional[str] = Field(default=None, foreign_key="crop_lots.id", index=True)
    # The date the reported quantity was actually harvested. On the lot rather than only the
    # month because harvest can straddle a month boundary within one crop.
    harvest_date: Optional[date] = None
    district_id: str = Field(foreign_key="districts.id", index=True)
    seri_circle_id: str = Field(foreign_key="sericulture_circles.id", index=True)
    yield_month: str = Field(max_length=7, index=True)
    is_primary_stage: bool = True
    planned_yield: float = 0
    actual_yield: float = 0
    next_month_plan: float = 0
    stock_balance: float = 0
    sold_quantity: float = 0
    # Rupees are NUMERIC(14, 2), never float -- see app/core/money.py. Quantities above
    # stay float on purpose: they are measurements, not money.
    sold_rate: Decimal = Field(default=Decimal("0.00"), max_digits=14, decimal_places=2)
    earning: Decimal = Field(default=Decimal("0.00"), max_digits=14, decimal_places=2)
    loss_reason_id: Optional[str] = Field(default=None, foreign_key="loss_reasons.id", index=True)
    remarks: Optional[str] = Field(default=None, max_length=500)
    # Who keyed this row. `entered_by_role` alone could not answer "which FIG President?",
    # and it was never actually assigned -- every row silently took the default, including
    # solo-farmer submissions where FIG_PRESIDENT is simply wrong. Both are now set from
    # the same user at every write path.
    #
    # Nullable because rows predating this column have no knowable author; a backfill
    # would be a guess. Deliberately not duplicated onto ByproductEntry/YieldInputEntry --
    # both carry a non-null parent_yield_id and already read farmer/fig/district off the
    # parent, so attribution is one join away.
    entered_by_user_id: Optional[str] = Field(default=None, foreign_key="users.id", index=True)
    entered_by_role: str = Field(default="FIG_PRESIDENT", max_length=20)
    submission_status: str = Field(default="Submitted", max_length=20)
    submitted_at: datetime = Field(default_factory=_now)
    created_at: datetime = Field(default_factory=_now)
    __table_args__ = (
        UniqueConstraint("farmer_id", "stap_id", "yield_month"),
        Index("ix_yields_stap_month_fig", "stap_id", "yield_month", "fig_id"),
    )


class ByproductEntry(SQLModel, table=True):
    __tablename__ = "byproduct_entries"
    id: str = Field(default_factory=_uuid, primary_key=True)
    parent_yield_id: str = Field(foreign_key="yields.id", index=True)
    farmer_id: str = Field(foreign_key="farmers.id", index=True)
    fig_id: Optional[str] = Field(default=None, foreign_key="figs.id", index=True)
    product_id: str = Field(foreign_key="products.id", index=True)
    district_id: str = Field(foreign_key="districts.id", index=True)
    seri_circle_id: str = Field(foreign_key="sericulture_circles.id", index=True)
    yield_month: str = Field(max_length=7, index=True)
    unit_of_measure: str = Field(max_length=30)
    quantity: float = 0
    planned_quantity: float = 0
    next_month_plan: float = 0
    stock_balance: float = 0
    sold_quantity: float = 0
    # Rupees are NUMERIC(14, 2), never float -- see app/core/money.py. Quantities above
    # stay float on purpose: they are measurements, not money.
    sold_rate: Decimal = Field(default=Decimal("0.00"), max_digits=14, decimal_places=2)
    earning: Decimal = Field(default=Decimal("0.00"), max_digits=14, decimal_places=2)
    loss_reason_id: Optional[str] = Field(default=None, foreign_key="loss_reasons.id", index=True)
    remarks: Optional[str] = Field(default=None, max_length=500)
    submission_status: str = Field(default="Submitted", max_length=20)
    submitted_at: datetime = Field(default_factory=_now)
    created_at: datetime = Field(default_factory=_now)
    __table_args__ = (
        UniqueConstraint("parent_yield_id", "product_id"),
        Index("ix_byproduct_farmer_month", "farmer_id", "yield_month"),
    )


class YieldInputEntry(SQLModel, table=True):
    __tablename__ = "yield_input_entries"
    id: str = Field(default_factory=_uuid, primary_key=True)
    parent_yield_id: str = Field(foreign_key="yields.id", index=True)
    # Attributing consumed input to the same crop as the output it eventually produces is
    # what makes the Yield View's Expected range correct across a month boundary. Without
    # it the ratio is computed per calendar month, so DFL brushed in July against cocoons
    # harvested in August reads as total failure followed by production from nothing.
    crop_lot_id: Optional[str] = Field(default=None, foreign_key="crop_lots.id", index=True)
    farmer_id: str = Field(foreign_key="farmers.id", index=True)
    fig_id: Optional[str] = Field(default=None, foreign_key="figs.id", index=True)
    product_id: str = Field(foreign_key="products.id", index=True)
    district_id: str = Field(foreign_key="districts.id", index=True)
    seri_circle_id: str = Field(foreign_key="sericulture_circles.id", index=True)
    yield_month: str = Field(max_length=7, index=True)
    unit_of_measure: str = Field(max_length=30)
    quantity: float = 0
    source_type_id: str = Field(foreign_key="input_source_types.id", index=True)
    scheme_id: Optional[str] = Field(default=None, foreign_key="schemes.id", index=True)
    remarks: Optional[str] = Field(default=None, max_length=500)
    submission_status: str = Field(default="Submitted", max_length=20)
    submitted_at: datetime = Field(default_factory=_now)
    created_at: datetime = Field(default_factory=_now)
    __table_args__ = (
        UniqueConstraint("parent_yield_id", "product_id"),
        Index("ix_yield_input_farmer_month", "farmer_id", "yield_month"),
    )


class Stock(SQLModel, table=True):
    __tablename__ = "stock"
    id: str = Field(default_factory=_uuid, primary_key=True)
    farmer_id: str = Field(foreign_key="farmers.id", index=True)
    fig_id: Optional[str] = Field(default=None, foreign_key="figs.id", index=True)
    product_id: str = Field(foreign_key="products.id", index=True)
    district_id: str = Field(foreign_key="districts.id", index=True)
    seri_circle_id: str = Field(foreign_key="sericulture_circles.id", index=True)
    opening_balance: float = 0
    closing_balance: float = 0
    is_perishable: bool = False
    last_produced_month: Optional[str] = Field(default=None, max_length=7)
    last_entry_at: datetime = Field(default_factory=_now)
    last_source_yield_id: Optional[str] = Field(default=None, foreign_key="yields.id")
    last_source_byproduct_id: Optional[str] = Field(default=None, foreign_key="byproduct_entries.id")
    updated_at: datetime = Field(default_factory=_now)
    __table_args__ = (UniqueConstraint("farmer_id", "product_id"),)


class MeetingCorrection(SQLModel, table=True):
    """A FIG President's proposed edit to an already-submitted meeting. The payload is stored
    verbatim (same shape as the original submission body) and never touches live Meeting/Yield_/
    ByproductEntry/YieldInputEntry/Stock rows until a District/State Admin accepts it — see
    routers/meetings.py's accept endpoint for the reconciliation logic."""
    __tablename__ = "meeting_corrections"
    id: str = Field(default_factory=_uuid, primary_key=True)
    meeting_id: str = Field(foreign_key="meetings.id", index=True)
    fig_id: str = Field(foreign_key="figs.id", index=True)
    submitted_by_user_id: str = Field(foreign_key="users.id")
    submitted_at: datetime = Field(default_factory=_now)
    payload: dict = Field(sa_column=Column(JSON))
    status: str = Field(default="PENDING", max_length=20)  # PENDING | ACCEPTED | REJECTED
    reviewed_by_user_id: Optional[str] = Field(default=None, foreign_key="users.id")
    reviewed_at: Optional[datetime] = None
    rejection_reason: Optional[str] = Field(default=None, sa_column=Column(Text))


class FarmerSubmission(SQLModel, table=True):
    """A solo (non-FIG) farmer's own monthly production/stock submission — the individual-farmer
    analog of Meeting, minus everything meeting-specific (no venue/attendance/minutes; there is no
    'meeting', just this farmer's own entries for the month)."""
    __tablename__ = "farmer_submissions"
    id: str = Field(default_factory=_uuid, primary_key=True)
    farmer_id: str = Field(foreign_key="farmers.id", index=True)
    submission_code: str = Field(max_length=30, unique=True, index=True)  # SERI-SUB-NNNNNN
    submission_month: str = Field(max_length=7, index=True)
    submitted_at: datetime = Field(default_factory=_now)
    created_at: datetime = Field(default_factory=_now)
    __table_args__ = (UniqueConstraint("farmer_id", "submission_month"),)


class FarmerSubmissionCorrection(SQLModel, table=True):
    """Mirrors MeetingCorrection exactly, one level down — a solo farmer's proposed resubmission,
    approved/rejected by their District Admin (not State Admin — a deliberately different approver
    than the FIG-meeting-correction workflow)."""
    __tablename__ = "farmer_submission_corrections"
    id: str = Field(default_factory=_uuid, primary_key=True)
    farmer_submission_id: str = Field(foreign_key="farmer_submissions.id", index=True)
    farmer_id: str = Field(foreign_key="farmers.id", index=True)
    submitted_by_user_id: str = Field(foreign_key="users.id")
    submitted_at: datetime = Field(default_factory=_now)
    payload: dict = Field(sa_column=Column(JSON))
    status: str = Field(default="PENDING", max_length=20)
    reviewed_by_user_id: Optional[str] = Field(default=None, foreign_key="users.id")
    reviewed_at: Optional[datetime] = None
    rejection_reason: Optional[str] = Field(default=None, sa_column=Column(Text))


class FarmerDraftEntry(SQLModel, table=True):
    """A FIG-member farmer's own, private, not-yet-visible entries for the current month — pure
    staging, consumed (deleted) once the FIG President finalizes the real Meeting for that
    farmer's FIG+month. One row per farmer per month; payload is a list of entry dicts in the
    exact same shape as MeetingIn.entries (one dict per stap_id the farmer has data for)."""
    __tablename__ = "farmer_draft_entries"
    id: str = Field(default_factory=_uuid, primary_key=True)
    farmer_id: str = Field(foreign_key="farmers.id", index=True)
    fig_id: str = Field(foreign_key="figs.id", index=True)
    draft_month: str = Field(max_length=7, index=True)
    payload: dict = Field(sa_column=Column(JSON))
    updated_at: datetime = Field(default_factory=_now)
    __table_args__ = (UniqueConstraint("farmer_id", "draft_month"),)


class CropLot(SQLModel, table=True):
    """One farmer's output from one crop of one activity.

    The unit of production the system was missing. A month is a reporting boundary; a crop is
    the real thing being grown, and it routinely spans two of them. Everything that was wrong
    because of that -- the Expected column across a month boundary, no forward visibility for
    an FPC, no stable identifier to quote a buyer -- follows from having no row like this.

    Keyed on (farmer, activity, season, year), and THAT CONSTRAINT IS THE STABLE-LOT-NUMBER
    GUARANTEE: a second lot for the same farmer, activity and crop is structurally impossible,
    so the number cannot change from one month to the next inside one crop.

    Keyed on activity rather than silk type alone because a farmer may run Eri and Muga in the
    same window, and may be both rearing and spinning -- a rearing crop yields cocoons and a
    spinning run consumes them, so they cannot share an identifier.

    crop_year is the year the crop STARTS: Jarua runs December into January.
    """
    __tablename__ = "crop_lots"
    id: str = Field(default_factory=_uuid, primary_key=True)
    # Opaque on purpose. Encoding season and silk type into the code looks helpful right up
    # until a season is corrected and the code becomes a lie; the UI shows a derived label
    # beside it instead, which regenerates from the attributes and cannot go stale.
    lot_code: str = Field(unique=True, max_length=30, index=True)
    farmer_id: str = Field(foreign_key="farmers.id", index=True)
    fig_id: Optional[str] = Field(default=None, foreign_key="figs.id", index=True)
    silk_type_id: str = Field(foreign_key="silk_types.id", index=True)
    activity_id: str = Field(foreign_key="activities.id", index=True)
    crop_season_id: str = Field(foreign_key="crop_seasons.id", index=True)
    crop_year: int = Field(index=True)
    land_id: Optional[str] = Field(default=None, foreign_key="lands.id")   # provenance
    # Denormalised from the farmer at write time, like Yield_/Stock, so district and circle
    # rollups never have to join through Fig -- which a solo farmer does not have.
    district_id: str = Field(foreign_key="districts.id", index=True)
    seri_circle_id: str = Field(foreign_key="sericulture_circles.id", index=True)
    start_date: Optional[date] = None              # brushing date -- the forecast anchor
    input_qty: Optional[float] = None              # e.g. DFL brushed, as declared at crop start
    input_product_id: Optional[str] = Field(default=None, foreign_key="products.id")
    expected_harvest_date: Optional[date] = None   # start_date + typical_cycle_days, overridable
    expected_output_qty: Optional[Decimal] = Field(default=None, max_digits=14, decimal_places=2)
    status: str = Field(default="PLANNED", max_length=20)
    # PLANNED | IN_REARING | HARVESTING | CLOSED | ABANDONED
    closed_at: Optional[datetime] = None
    remarks: Optional[str] = Field(default=None, sa_column=Column(Text))
    created_by_user_id: str = Field(foreign_key="users.id")
    created_at: datetime = Field(default_factory=_now)
    updated_at: datetime = Field(default_factory=_now)
    __table_args__ = (
        UniqueConstraint("farmer_id", "activity_id", "crop_season_id", "crop_year"),
        Index("ix_crop_lots_district_status", "district_id", "status"),
    )


class SubmissionPause(SQLModel, table=True):
    """A declared period during which a FIG or solo farmer is not producing, and therefore
    owes no monthly submission.

    Without this, a group that rears seasonally reads as Pending all through the off-season:
    the data says they are late when they are not, the noise buries whoever genuinely is late,
    and it quietly pressures people into submitting something rather than nothing.

    Self-declared with no approval gate, because a queue would reintroduce exactly the problem
    being solved -- the FIG reads as overdue until someone acts on it. A District Admin can
    override instead.

    Closed periods only. An open-ended pause would let an entity vanish from every report
    permanently, and nobody would notice, because the overdue flag that would have raised it is
    the very thing being suppressed.

    Deliberately NOT derived from crop lots: derivation fails silently, so a FIG that forgot to
    record a crop start would be marked "not expected" and disappear from oversight. An explicit
    declaration cannot fail that way. The safe direction -- opening a crop cancels a pause -- is
    wired up in routers/crop_lots.py.
    """
    __tablename__ = "submission_pauses"
    id: str = Field(default_factory=_uuid, primary_key=True)
    # Polymorphic owner with no FK, matching AssetInstance: the same logic serves FIGs and
    # solo farmers, and two tables would mean duplicating every query.
    owner_type: str = Field(max_length=10, index=True)      # FIG | FARMER
    owner_id: str = Field(index=True)
    # Denormalised so a District Admin can list pauses without joining through a polymorphic
    # owner -- same reasoning as the district_id already carried on Yield_ and Stock.
    district_id: str = Field(foreign_key="districts.id", index=True)
    from_month: str = Field(max_length=7, index=True)       # YYYY-MM, inclusive
    to_month: str = Field(max_length=7, index=True)         # YYYY-MM, inclusive
    reason_code: str = Field(max_length=30)
    remarks: Optional[str] = Field(default=None, sa_column=Column(Text))
    declared_by_user_id: str = Field(foreign_key="users.id")
    declared_at: datetime = Field(default_factory=_now)
    # Cancel, never delete -- matches the no-hard-delete convention for transactional rows.
    cancelled_by_user_id: Optional[str] = Field(default=None, foreign_key="users.id")
    cancelled_at: Optional[datetime] = None
    cancel_reason: Optional[str] = Field(default=None, sa_column=Column(Text))
    __table_args__ = (
        Index("ix_submission_pauses_owner", "owner_type", "owner_id"),
        Index("ix_submission_pauses_window", "from_month", "to_month"),
    )


class ForecastSnapshot(SQLModel, table=True):
    """What a crop was expected to yield, as of a given day.

    Written periodically rather than overwriting the lot's estimate, because accuracy history
    cannot be reconstructed after the fact -- once a crop is harvested, what anyone believed
    about it eight weeks earlier is gone unless it was written down at the time.

    That history is what eventually lets an FPC say "our eight-week forecast has landed within
    6% for the last five crops", which is the difference between a projection and something a
    purchase commitment can rest on. Cheap now; impossible later.
    """
    __tablename__ = "forecast_snapshots"
    id: str = Field(default_factory=_uuid, primary_key=True)
    taken_on: date = Field(index=True)
    crop_lot_id: str = Field(foreign_key="crop_lots.id", index=True)
    expected_harvest_date: Optional[date] = None
    expected_output_qty: Optional[Decimal] = Field(default=None, max_digits=14, decimal_places=2)
    input_qty: Optional[float] = None
    status: str = Field(max_length=20)
    created_at: datetime = Field(default_factory=_now)
    # One snapshot per lot per day: re-running the job is then harmless.
    __table_args__ = (UniqueConstraint("crop_lot_id", "taken_on"),)

"""Crop lots — resolving, numbering and forecasting one crop.

A crop lot is the unit of production the system was missing. Everything here exists so that
one crop keeps one identity across the months it spans, and so a lot that is still in the
ground can say what it is expected to yield and roughly when.
"""
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy.orm import Session

from app.core.money import to_money
from app.models import (
    Activity, ConversionStandard, CropLot, CropSeason, Farmer, FigMember, Product,
    SilkType, SilkTypeActivityProduct,
)

LOT_STATUSES = ("PLANNED", "IN_REARING", "HARVESTING", "CLOSED", "ABANDONED")
OPEN_STATUSES = ("PLANNED", "IN_REARING", "HARVESTING")


def lot_code(seq: int) -> str:
    return f"SERI-LOT-{seq:06d}"


def next_lot_seq(db: Session) -> int:
    """Next lot number, counting rows already pending in this session.

    The session is autoflush=False, so lots added earlier in the same transaction are invisible
    to the query below. Without the db.new pass, a caller that opens several lots before one
    commit hands every one of them the same code and trips the unique constraint -- exactly the
    bug that bit asset codes (see services/assets.py's next_asset_seq)."""
    codes = [c for (c,) in db.query(CropLot.lot_code).all()]
    codes += [obj.lot_code for obj in db.new if isinstance(obj, CropLot)]
    max_num = 0
    for code in codes:
        try:
            max_num = max(max_num, int(code.rsplit("-", 1)[-1]))
        except (ValueError, AttributeError):
            continue
    return max_num + 1


def default_season(db: Session, silk_type_id: str, on_date: date) -> Optional[CropSeason]:
    """Best guess at which crop a date falls in, used only to pre-select the picker.

    Seasons that wrap the year boundary (Jarua, December into January) are handled by testing
    start <= m <= end normally, and start <= m OR m <= end when the range wraps. Returns None
    when a silk type has no seasons configured yet -- which is Eri and Mulberry today, and is
    a data gap, not an error."""
    seasons = db.query(CropSeason).filter(
        CropSeason.silk_type_id == silk_type_id, CropSeason.is_active).order_by(
        CropSeason.sequence).all()
    if not seasons:
        return None
    m = on_date.month
    for s in seasons:
        start, end = s.typical_start_month, s.typical_end_month
        if start is None or end is None:
            continue
        if start <= end:
            if start <= m <= end:
                return s
        elif m >= start or m <= end:
            return s
    return seasons[0]


def crop_year_for(season: CropSeason, on_date: date) -> int:
    """The year the crop STARTS.

    For a wrapping season, a date in the tail months (January, for a December-January crop)
    belongs to the crop that began the previous calendar year."""
    start, end = season.typical_start_month, season.typical_end_month
    if start is not None and end is not None and start > end and on_date.month <= end:
        return on_date.year - 1
    return on_date.year


def expected_output_range(db: Session, silk_type_id: str, input_product_id: Optional[str],
                          input_qty: Optional[float]) -> tuple[Optional[Decimal], Optional[Decimal]]:
    """Expected output for a lot, from the State Admin's conversion standards.

    Deliberately a range, never a single number: an FPC that signs a supply contract against a
    point estimate and then gets hit by weather defaults on a fashion house. Returns (None, None)
    when no standard covers the pair, which is a normal state and not a failure."""
    if not input_product_id or not input_qty:
        return None, None
    standards = db.query(ConversionStandard).filter(
        ConversionStandard.silk_type_id == silk_type_id,
        ConversionStandard.input_product_id == input_product_id,
        ConversionStandard.is_active).all()
    if not standards:
        return None, None
    lo = min(s.min_pct for s in standards)
    hi = max(s.max_pct for s in standards)
    return to_money(input_qty * lo / 100), to_money(input_qty * hi / 100)


def forecast_harvest_date(season: Optional[CropSeason], start: Optional[date]) -> Optional[date]:
    if not start or not season or not season.typical_cycle_days:
        return None
    return start + timedelta(days=season.typical_cycle_days)


def activity_silk_type(db: Session, activity_id: str) -> Optional[str]:
    a = db.query(Activity).filter(Activity.id == activity_id).first()
    return a.silk_type_id if a else None


def active_fig_id(db: Session, farmer_id: str) -> Optional[str]:
    m = db.query(FigMember).filter(
        FigMember.farmer_id == farmer_id, FigMember.is_active).first()
    return m.fig_id if m else None


def open_lot_for(db: Session, farmer_id: str, activity_id: str,
                 crop_season_id: str, crop_year: int) -> Optional[CropLot]:
    return db.query(CropLot).filter(
        CropLot.farmer_id == farmer_id, CropLot.activity_id == activity_id,
        CropLot.crop_season_id == crop_season_id, CropLot.crop_year == crop_year).first()


def lots_open_for_activity(db: Session, farmer_id: str, activity_id: str) -> list[CropLot]:
    """Open lots for this farmer and activity, newest crop year first — what the monthly
    submission form pre-selects from."""
    return db.query(CropLot).filter(
        CropLot.farmer_id == farmer_id, CropLot.activity_id == activity_id,
        CropLot.status.in_(OPEN_STATUSES)).order_by(CropLot.crop_year.desc()).all()


def default_input_product(db: Session, activity_id: str) -> Optional[str]:
    """The activity's single INPUT product, when it has exactly one — which is the common case
    (Eri Rearing consumes Eri Egg (DFL) and nothing else), so the crop-start form can pre-fill
    it and the farmer only types a quantity. An ambiguous activity returns None and asks."""
    rows = db.query(SilkTypeActivityProduct).filter(
        SilkTypeActivityProduct.activity_id == activity_id,
        SilkTypeActivityProduct.role == "INPUT").all()
    return rows[0].product_id if len(rows) == 1 else None


def serialize_lot(db: Session, lot: CropLot, *, names: Optional[dict] = None) -> dict:
    """Flat dict for the API.

    `names` lets a caller pass pre-batched lookups when serializing many lots, so a list
    endpoint does not run five queries per row. The human label is derived here rather than
    stored: a season corrected in Master Data must not leave a stale label frozen on the row."""
    names = names or {}
    season = names.get("seasons", {}).get(lot.crop_season_id) or db.query(CropSeason).filter(
        CropSeason.id == lot.crop_season_id).first()
    silk = names.get("silk_types", {}).get(lot.silk_type_id) or db.query(SilkType).filter(
        SilkType.id == lot.silk_type_id).first()
    activity = names.get("activities", {}).get(lot.activity_id) or db.query(Activity).filter(
        Activity.id == lot.activity_id).first()
    farmer = names.get("farmers", {}).get(lot.farmer_id) or db.query(Farmer).filter(
        Farmer.id == lot.farmer_id).first()
    product = None
    if lot.input_product_id:
        product = names.get("products", {}).get(lot.input_product_id) or db.query(Product).filter(
            Product.id == lot.input_product_id).first()
    farmer_name = f"{farmer.first_name} {farmer.last_name}".strip() if farmer else None
    label_bits = [
        lot.lot_code,
        silk.silk_type_name if silk else None,
        f"{season.season_name} {lot.crop_year}" if season else str(lot.crop_year),
        farmer_name,
    ]
    return {
        "id": lot.id, "lot_code": lot.lot_code,
        "label": " · ".join([b for b in label_bits if b]),
        "farmer_id": lot.farmer_id, "farmer_name": farmer_name,
        "farmer_code": farmer.farmer_code if farmer else None,
        "fig_id": lot.fig_id,
        "silk_type_id": lot.silk_type_id,
        "silk_type_name": silk.silk_type_name if silk else None,
        "activity_id": lot.activity_id,
        "activity_name": activity.activity_name if activity else None,
        "crop_season_id": lot.crop_season_id,
        "season_name": season.season_name if season else None,
        "crop_year": lot.crop_year,
        "land_id": lot.land_id,
        "district_id": lot.district_id, "seri_circle_id": lot.seri_circle_id,
        "start_date": lot.start_date, "input_qty": lot.input_qty,
        "input_product_id": lot.input_product_id,
        "input_product_name": product.product_name if product else None,
        "input_unit_of_measure": product.unit_of_measure if product else None,
        "expected_harvest_date": lot.expected_harvest_date,
        "expected_output_qty": lot.expected_output_qty,
        "status": lot.status, "closed_at": lot.closed_at, "remarks": lot.remarks,
        "created_at": lot.created_at,
    }

"""What is coming, and roughly when — the forward view an FPC needs to find buyers.

Everything the MIS produced until now looked backwards. An FPC has to be able to tell a
fashion house "we will have N tonnes of Eri in eight weeks" while there is still time to sell
it, and that is only possible because a crop lot records what went into the ground on the day
it went in.

Three rules this module is built around, each of which is a way of not lying to a buyer:

1. **Never a single number.** Output is always a range, taken from the State Admin's conversion
   standards. An FPC that signs against a point estimate and then gets hit by weather defaults
   on a real contract.
2. **Tiered by how much is actually known.** A crop already in the ground is nearly banked; a
   figure a farmer typed as next month's plan is not; last year's yield for the same season is
   weaker still. Merging them into one number would hide exactly the thing a buyer needs.
3. **Name the product.** Cocoon, raw silk and fabric differ by roughly an order of magnitude,
   so an unlabelled tonnage is a commercial hazard rather than a useful figure.
"""
from collections import defaultdict
from datetime import date
from typing import Optional

from sqlalchemy.orm import Session

from app.models import (
    Activity, ConversionStandard, CropLot, CropSeason, Fig, Product, SilkType,
    SilkTypeActivityProduct, Yield_,
)
from app.services.crop_lots import OPEN_STATUSES

# Ordered strongest-evidence first; the UI shows them in this order.
TIERS = ("in_rearing", "planned", "last_year")
TIER_LABELS = {
    "in_rearing": "In rearing",
    "planned": "Planned",
    "last_year": "Same season last year",
}
TIER_CONFIDENCE = {"in_rearing": "High", "planned": "Medium", "last_year": "Low"}


def _month_key(d: date) -> str:
    return d.strftime("%Y-%m")


def _prev_month(month: str) -> str:
    y, m = int(month[:4]), int(month[5:7])
    return f"{y - 1:04d}-12" if m == 1 else f"{y:04d}-{m - 1:02d}"


def _months_in(from_month: str, to_month: str) -> list[str]:
    out, cur = [], from_month
    # Bounded so a malformed range cannot spin: 10 years is far past anything useful here.
    for _ in range(121):
        if cur > to_month:
            break
        out.append(cur)
        y, m = int(cur[:4]), int(cur[5:7])
        cur = f"{y + 1:04d}-01" if m == 12 else f"{y:04d}-{m + 1:02d}"
    return out


def _standards_by_input(db: Session) -> dict[tuple[str, str], list[ConversionStandard]]:
    out: dict[tuple[str, str], list[ConversionStandard]] = defaultdict(list)
    for s in db.query(ConversionStandard).filter(ConversionStandard.is_active).all():
        out[(s.silk_type_id, s.input_product_id)].append(s)
    return out


def supply_forecast(db: Session, from_month: str, to_month: str,
                    silk_type_id: Optional[str] = None,
                    district_id: Optional[str] = None) -> dict:
    """Expected output per harvest month per product, split by evidence tier.

    `district_id` scopes a District Admin. Harvest month comes from the lot's forecast harvest
    date (start date plus the season's typical cycle), which is why crop_seasons.typical_cycle_days
    is the load-bearing field in this whole feature."""
    months = _months_in(from_month, to_month)
    if not months:
        return {"from_month": from_month, "to_month": to_month, "months": [],
                "rows": [], "by_fig": [], "tiers": [
                    {"key": t, "label": TIER_LABELS[t], "confidence": TIER_CONFIDENCE[t]}
                    for t in TIERS]}

    products = {p.id: p for p in db.query(Product).all()}
    silk_types = {s.id: s.silk_type_name for s in db.query(SilkType).all()}
    figs = {f.id: f.fig_name for f in db.query(Fig).all()}
    standards = _standards_by_input(db)

    # (month, product_id, tier) -> [min, max]; and (month, product_id) -> contributing lots
    cell: dict[tuple[str, str, str], list[float]] = defaultdict(lambda: [0.0, 0.0])
    lot_count: dict[tuple[str, str], int] = defaultdict(int)
    fig_cell: dict[tuple[str, str], list[float]] = defaultdict(lambda: [0.0, 0.0])

    # ---- Tier 1: crops already in the ground. The only tier that is nearly banked.
    lot_q = db.query(CropLot).filter(
        CropLot.status.in_(OPEN_STATUSES),
        CropLot.expected_harvest_date.isnot(None),
        CropLot.input_qty.isnot(None))
    if silk_type_id:
        lot_q = lot_q.filter(CropLot.silk_type_id == silk_type_id)
    if district_id:
        lot_q = lot_q.filter(CropLot.district_id == district_id)
    for lot in lot_q.all():
        month = _month_key(lot.expected_harvest_date)
        if month not in months:
            continue
        for s in standards.get((lot.silk_type_id, lot.input_product_id or ""), []):
            lo = lot.input_qty * s.min_pct / 100
            hi = lot.input_qty * s.max_pct / 100
            c = cell[(month, s.output_product_id, "in_rearing")]
            c[0] += lo
            c[1] += hi
            lot_count[(month, s.output_product_id)] += 1
            if lot.fig_id:
                fc = fig_cell[(lot.fig_id, s.output_product_id)]
                fc[0] += lo
                fc[1] += hi

    # ---- Tier 2: what farmers said they would produce next month. Already collected every
    # month and, until now, aggregated nowhere.
    plan_q = db.query(Yield_.product_id, Yield_.yield_month,
                      Yield_.next_month_plan, Yield_.fig_id).filter(
        Yield_.next_month_plan > 0,
        Yield_.yield_month.in_([_prev_month(m) for m in months]))
    if district_id:
        plan_q = plan_q.filter(Yield_.district_id == district_id)
    for product_id, ymonth, plan, fig_id in plan_q.all():
        month = _months_in(ymonth, ymonth)[0]
        # the plan recorded in `ymonth` is for the month after it
        y, m = int(month[:4]), int(month[5:7])
        target = f"{y + 1:04d}-01" if m == 12 else f"{y:04d}-{m + 1:02d}"
        if target not in months:
            continue
        p = products.get(product_id)
        if silk_type_id and (not p or p.silk_type_id != silk_type_id):
            continue
        c = cell[(target, product_id, "planned")]
        c[0] += float(plan or 0)
        c[1] += float(plan or 0)

    # ---- Tier 3: the same crop season a year ago. A capacity proxy for windows beyond the
    # current cycle -- weakest evidence, and empty until a season has actually been through
    # once, which is honest rather than a gap.
    seasons = {s.id: s for s in db.query(CropSeason).all()}
    hist_q = db.query(CropLot, Yield_).join(Yield_, Yield_.crop_lot_id == CropLot.id).filter(
        CropLot.status == "CLOSED")
    if district_id:
        hist_q = hist_q.filter(CropLot.district_id == district_id)
    if silk_type_id:
        hist_q = hist_q.filter(CropLot.silk_type_id == silk_type_id)
    for lot, y in hist_q.all():
        season = seasons.get(lot.crop_season_id)
        if not season or not lot.expected_harvest_date:
            continue
        # project last year's harvest month forward one year
        d = lot.expected_harvest_date
        try:
            target = _month_key(d.replace(year=d.year + 1))
        except ValueError:
            continue
        if target not in months:
            continue
        c = cell[(target, y.product_id, "last_year")]
        c[0] += float(y.actual_yield or 0)
        c[1] += float(y.actual_yield or 0)

    rows = []
    for (month, product_id, tier), (lo, hi) in sorted(cell.items()):
        p = products.get(product_id)
        rows.append({
            "month": month,
            "product_id": product_id,
            "product_name": p.product_name if p else product_id,
            "unit_of_measure": p.unit_of_measure if p else None,
            "silk_type_name": silk_types.get(p.silk_type_id) if p and p.silk_type_id else None,
            "tier": tier,
            "tier_label": TIER_LABELS[tier],
            "confidence": TIER_CONFIDENCE[tier],
            "min": round(lo, 3),
            "max": round(hi, 3),
            "lots": lot_count.get((month, product_id), 0) if tier == "in_rearing" else 0,
        })

    by_fig = []
    for (fig_id, product_id), (lo, hi) in sorted(fig_cell.items()):
        p = products.get(product_id)
        by_fig.append({
            "fig_id": fig_id, "fig_name": figs.get(fig_id),
            "product_id": product_id,
            "product_name": p.product_name if p else product_id,
            "unit_of_measure": p.unit_of_measure if p else None,
            "min": round(lo, 3), "max": round(hi, 3),
        })

    return {
        "from_month": from_month, "to_month": to_month, "months": months,
        "rows": rows,
        # Which groups to send trucks to. In-rearing only: it is the one tier tied to a
        # specific FIG's specific crop.
        "by_fig": by_fig,
        "tiers": [{"key": t, "label": TIER_LABELS[t], "confidence": TIER_CONFIDENCE[t]}
                  for t in TIERS],
    }

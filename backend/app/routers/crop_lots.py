"""Crop lots — opening a crop, listing them, and closing one.

The crop-start event is deliberately tiny and separate from the monthly submission: "brushed
500 DFL of Eri, plot A, 12 September", recorded the day it happens, on a phone. That matters
more than it sounds. With monthly-only reporting you learn about a crop up to a month late,
and for a 25-30 day Mulberry cycle that means learning about it AFTER harvest, which would
make the supply forecast worthless.
"""
from datetime import date, datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.db import get_session, commit_or_conflict
from app.core.deps import get_current_user, require_roles
from app.core.scope import active_district
from app.models import (
    Activity, CropLot, CropSeason, Farmer, FigMember, Product, SilkType, User, _now,
)
from app.services import crop_lots as svc

router = APIRouter(prefix="/crop-lots", tags=["crop_lots"])

_PAGE_SIZES = {10, 20, 50, 100}


class CropLotIn(BaseModel):
    farmer_id: str
    activity_id: str
    crop_season_id: Optional[str] = None   # defaulted from start_date when omitted
    crop_year: Optional[int] = None
    start_date: Optional[date] = None
    input_qty: Optional[float] = Field(default=None, ge=0)
    input_product_id: Optional[str] = None
    land_id: Optional[str] = None
    status: Optional[str] = None
    remarks: Optional[str] = None


class CropLotUpdateIn(BaseModel):
    start_date: Optional[date] = None
    input_qty: Optional[float] = Field(default=None, ge=0)
    input_product_id: Optional[str] = None
    land_id: Optional[str] = None
    expected_harvest_date: Optional[date] = None
    status: Optional[str] = None
    remarks: Optional[str] = None


def _assert_may_write(db: Session, user: User, farmer: Farmer) -> None:
    """Who may open or change a crop for this farmer.

    A FARMER acts only for themselves; a FIG President only for an active member of their own
    FIG; a District Admin only inside the district they are currently acting as. State Admin is
    read-only here, matching the Phase BM decision that SA does not edit farmer or FIG records."""
    if user.role == "FARMER":
        if farmer.id != user.farmer_id:
            raise HTTPException(403, "Not your record")
        return
    if user.role == "FIG_PRESIDENT":
        member = db.query(FigMember).filter(
            FigMember.farmer_id == farmer.id, FigMember.fig_id == user.fig_id,
            FigMember.is_active).first()
        if not member:
            raise HTTPException(403, "That farmer is not an active member of your FIG")
        return
    if user.role == "DISTRICT_ADMIN":
        if farmer.district_id != active_district(user):
            raise HTTPException(403, "District scope mismatch")
        return
    raise HTTPException(403, "State Admin has read-only access to crop lots")


def _visible(db: Session, user: User, q):
    if user.role == "STATE_ADMIN":
        return q
    if user.role == "DISTRICT_ADMIN":
        return q.filter(CropLot.district_id == active_district(user))
    if user.role == "FIG_PRESIDENT":
        member_ids = [m.farmer_id for m in db.query(FigMember).filter(
            FigMember.fig_id == user.fig_id, FigMember.is_active).all()]
        return q.filter(CropLot.farmer_id.in_(member_ids or [""]))
    return q.filter(CropLot.farmer_id == (user.farmer_id or ""))


def _cancel_covering_pause(db: Session, lot: CropLot) -> None:
    """Opening a crop is evidence of activity, so it ends any dormancy covering that month.

    Only ever in this direction: a declared pause must never silently close someone's open
    lots. Imported lazily so this module does not depend on the dormancy work loading first."""
    try:
        from app.services.submission_expectation import cancel_pause_for_activity
    except ImportError:
        return
    owner_type = "FIG" if lot.fig_id else "FARMER"
    owner_id = lot.fig_id or lot.farmer_id
    month = (lot.start_date or date.today()).strftime("%Y-%m")
    cancel_pause_for_activity(db, owner_type, owner_id, month,
                              f"Superseded by crop {lot.lot_code}")


@router.get("")
def list_crop_lots(farmer_id: Optional[str] = None, activity_id: Optional[str] = None,
                   status: Optional[str] = None, open_only: bool = False,
                   page: Optional[int] = None, page_size: Optional[int] = None,
                   user: User = Depends(get_current_user), db: Session = Depends(get_session)):
    q = _visible(db, user, db.query(CropLot))
    if farmer_id:
        q = q.filter(CropLot.farmer_id == farmer_id)
    if activity_id:
        q = q.filter(CropLot.activity_id == activity_id)
    if status:
        q = q.filter(CropLot.status == status)
    if open_only:
        q = q.filter(CropLot.status.in_(svc.OPEN_STATUSES))
    q = q.order_by(CropLot.created_at.desc())

    total = q.count()
    if page is not None:
        size = page_size or 20
        if size not in _PAGE_SIZES:
            raise HTTPException(400, "page_size must be one of 10, 20, 50, 100")
        rows = q.offset((page - 1) * size).limit(size).all()
    else:
        rows = q.all()

    names = {
        "seasons": {s.id: s for s in db.query(CropSeason).all()},
        "silk_types": {s.id: s for s in db.query(SilkType).all()},
        "activities": {a.id: a for a in db.query(Activity).all()},
        "farmers": {f.id: f for f in db.query(Farmer).filter(
            Farmer.id.in_([r.farmer_id for r in rows] or [""])).all()},
        "products": {p.id: p for p in db.query(Product).all()},
    }
    items = [svc.serialize_lot(db, r, names=names) for r in rows]
    return {"items": items, "total": total} if page is not None else items


@router.get("/options")
def crop_lot_options(farmer_id: str, activity_id: str,
                     user: User = Depends(get_current_user), db: Session = Depends(get_session)):
    """What the crop line in the submission form needs: this farmer's open lots for this
    activity, plus a sensible default season and input product if they want to start a new one.

    `seasons` empty means the silk type has no crop calendar configured yet (Eri and Mulberry
    today) — the form then hides the crop line entirely and the farmer submits as before."""
    farmer = db.query(Farmer).filter(Farmer.id == farmer_id).first()
    if not farmer:
        raise HTTPException(404, "Farmer not found")
    silk_type_id = svc.activity_silk_type(db, activity_id)
    if not silk_type_id:
        raise HTTPException(404, "Activity not found")
    seasons = db.query(CropSeason).filter(
        CropSeason.silk_type_id == silk_type_id, CropSeason.is_active).order_by(
        CropSeason.sequence).all()
    today = datetime.now(timezone.utc).date()
    suggested = svc.default_season(db, silk_type_id, today)
    return {
        "silk_type_id": silk_type_id,
        "seasons": [{"id": s.id, "season_name": s.season_name, "sequence": s.sequence,
                     "typical_cycle_days": s.typical_cycle_days} for s in seasons],
        "suggested_season_id": suggested.id if suggested else None,
        "suggested_crop_year": svc.crop_year_for(suggested, today) if suggested else today.year,
        "default_input_product_id": svc.default_input_product(db, activity_id),
        "open_lots": [svc.serialize_lot(db, l) for l in
                      svc.lots_open_for_activity(db, farmer_id, activity_id)],
    }


@router.post("")
def create_crop_lot(body: CropLotIn,
                    user: User = Depends(require_roles("FARMER", "FIG_PRESIDENT", "DISTRICT_ADMIN")),
                    db: Session = Depends(get_session)):
    farmer = db.query(Farmer).filter(Farmer.id == body.farmer_id).first()
    if not farmer:
        raise HTTPException(404, "Farmer not found")
    if not farmer.is_active:
        raise HTTPException(400, "This farmer is deactivated")
    _assert_may_write(db, user, farmer)

    silk_type_id = svc.activity_silk_type(db, body.activity_id)
    if not silk_type_id:
        raise HTTPException(404, "Activity not found")

    start = body.start_date or datetime.now(timezone.utc).date()
    season_id, crop_year = body.crop_season_id, body.crop_year
    if not season_id:
        s = svc.default_season(db, silk_type_id, start)
        if not s:
            raise HTTPException(
                400,
                "This silk type has no crop seasons configured yet — a State Admin must add "
                "them under Master Data > Crop Seasons before a crop can be opened for it")
        season_id, crop_year = s.id, crop_year or svc.crop_year_for(s, start)
    season = db.query(CropSeason).filter(CropSeason.id == season_id).first()
    if not season:
        raise HTTPException(404, "Crop season not found")
    if season.silk_type_id != silk_type_id:
        raise HTTPException(400, "That crop season belongs to a different silk type")
    crop_year = crop_year or svc.crop_year_for(season, start)

    existing = svc.open_lot_for(db, farmer.id, body.activity_id, season_id, crop_year)
    if existing:
        raise HTTPException(
            400,
            f"A crop lot already exists for this farmer, activity and season ({existing.lot_code}) "
            f"— record against it rather than opening a second one")

    if body.status and body.status not in svc.LOT_STATUSES:
        raise HTTPException(400, f"status must be one of {', '.join(svc.LOT_STATUSES)}")

    input_product_id = body.input_product_id or svc.default_input_product(db, body.activity_id)
    _, exp_max = svc.expected_output_range(db, silk_type_id, input_product_id, body.input_qty)

    lot = CropLot(
        lot_code=svc.lot_code(svc.next_lot_seq(db)),
        farmer_id=farmer.id,
        fig_id=svc.active_fig_id(db, farmer.id),
        silk_type_id=silk_type_id,
        activity_id=body.activity_id,
        crop_season_id=season_id,
        crop_year=crop_year,
        land_id=body.land_id,
        district_id=farmer.district_id,
        seri_circle_id=farmer.seri_circle_id,
        start_date=start,
        input_qty=body.input_qty,
        input_product_id=input_product_id,
        expected_harvest_date=svc.forecast_harvest_date(season, start),
        expected_output_qty=exp_max,
        status=body.status or ("IN_REARING" if body.input_qty else "PLANNED"),
        remarks=body.remarks,
        created_by_user_id=user.id,
    )
    db.add(lot)
    _cancel_covering_pause(db, lot)
    commit_or_conflict(db, "A crop lot already exists for this farmer, activity and season")
    db.refresh(lot)
    return svc.serialize_lot(db, lot)


@router.get("/{lot_id}")
def get_crop_lot(lot_id: str, user: User = Depends(get_current_user),
                 db: Session = Depends(get_session)):
    lot = _visible(db, user, db.query(CropLot).filter(CropLot.id == lot_id)).first()
    if not lot:
        raise HTTPException(404, "Crop lot not found")
    return svc.serialize_lot(db, lot)


@router.patch("/{lot_id}")
def update_crop_lot(lot_id: str, body: CropLotUpdateIn,
                    user: User = Depends(require_roles("FARMER", "FIG_PRESIDENT", "DISTRICT_ADMIN")),
                    db: Session = Depends(get_session)):
    lot = db.query(CropLot).filter(CropLot.id == lot_id).first()
    if not lot:
        raise HTTPException(404, "Crop lot not found")
    farmer = db.query(Farmer).filter(Farmer.id == lot.farmer_id).first()
    _assert_may_write(db, user, farmer)

    if body.status is not None:
        if body.status not in svc.LOT_STATUSES:
            raise HTTPException(400, f"status must be one of {', '.join(svc.LOT_STATUSES)}")
        lot.status = body.status
        lot.closed_at = _now() if body.status in ("CLOSED", "ABANDONED") else None
    for field in ("start_date", "input_qty", "input_product_id", "land_id",
                  "expected_harvest_date", "remarks"):
        val = getattr(body, field)
        if val is not None:
            setattr(lot, field, val)

    # Re-derive the forecast whenever its two inputs move, unless the admin overrode the date
    # explicitly in this same request.
    season = db.query(CropSeason).filter(CropSeason.id == lot.crop_season_id).first()
    if body.expected_harvest_date is None and (body.start_date is not None):
        lot.expected_harvest_date = svc.forecast_harvest_date(season, lot.start_date)
    if body.input_qty is not None or body.input_product_id is not None:
        _, exp_max = svc.expected_output_range(
            db, lot.silk_type_id, lot.input_product_id, lot.input_qty)
        lot.expected_output_qty = exp_max

    lot.updated_at = _now()
    db.commit()
    db.refresh(lot)
    return svc.serialize_lot(db, lot)

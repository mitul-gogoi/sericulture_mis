"""Declared dormancy — a FIG or solo farmer saying it is not producing for a stated window.

Self-declared, no approval gate: an approval queue would reintroduce the exact problem being
solved, because the FIG keeps reading as overdue until someone acts. A District Admin overrides
by cancelling instead.
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.db import get_session
from app.core.deps import get_current_user, require_roles
from app.core.scope import active_district
from app.models import District, Farmer, Fig, FigMember, SubmissionPause, User, _now
from app.services.submission_expectation import (
    MAX_PAUSE_MONTHS, REASON_CODES, REASON_LABELS, months_between, overlapping_pause,
)

router = APIRouter(prefix="/submission-pauses", tags=["submission_pauses"])

_MONTH_LEN = 7


class PauseIn(BaseModel):
    owner_type: str = Field(pattern="^(FIG|FARMER)$")
    owner_id: str
    from_month: str = Field(min_length=_MONTH_LEN, max_length=_MONTH_LEN)
    to_month: str = Field(min_length=_MONTH_LEN, max_length=_MONTH_LEN)
    reason_code: str
    remarks: Optional[str] = None


class PauseCancelIn(BaseModel):
    cancel_reason: str = Field(min_length=1)


def _owner(db: Session, owner_type: str, owner_id: str):
    if owner_type == "FIG":
        row = db.query(Fig).filter(Fig.id == owner_id).first()
        if not row:
            raise HTTPException(404, "FIG not found")
        return row, row.district_id, row.fig_name
    row = db.query(Farmer).filter(Farmer.id == owner_id).first()
    if not row:
        raise HTTPException(404, "Farmer not found")
    return row, row.district_id, f"{row.first_name} {row.last_name}".strip()


def _assert_may_declare(db: Session, user: User, owner_type: str, owner_id: str,
                        district_id: str) -> None:
    """A FIG President pauses their own FIG; a solo farmer pauses themselves; a District Admin
    pauses anyone in the district they are acting as. State Admin is read-only, matching the
    Phase BM decision that SA does not edit FIG or farmer records.

    A FIG-member farmer cannot pause themselves — they report through their President, so their
    own dormancy is not a separate fact."""
    if user.role == "FIG_PRESIDENT":
        if owner_type != "FIG" or owner_id != user.fig_id:
            raise HTTPException(403, "You can only do this for your own FIG")
        return
    if user.role == "FARMER":
        if owner_type != "FARMER" or owner_id != user.farmer_id:
            raise HTTPException(403, "Not your record")
        if db.query(FigMember).filter(FigMember.farmer_id == user.farmer_id,
                                      FigMember.is_active).first():
            raise HTTPException(
                400, "You report through your FIG President, so your FIG declares this, not you")
        return
    if user.role == "DISTRICT_ADMIN":
        if district_id != active_district(user):
            raise HTTPException(403, "District scope mismatch")
        return
    raise HTTPException(403, "State Admin has read-only access to submission pauses")


def _serialize(p: SubmissionPause, owner_name: Optional[str],
               district_name: Optional[str]) -> dict:
    return {
        "id": p.id, "owner_type": p.owner_type, "owner_id": p.owner_id,
        "owner_name": owner_name,
        "district_id": p.district_id, "district_name": district_name,
        "from_month": p.from_month, "to_month": p.to_month,
        "reason_code": p.reason_code,
        "reason_label": REASON_LABELS.get(p.reason_code, p.reason_code),
        "remarks": p.remarks,
        "declared_at": p.declared_at,
        "cancelled_at": p.cancelled_at, "cancel_reason": p.cancel_reason,
        "is_active": p.cancelled_at is None,
    }


def _hydrate(db: Session, rows: list[SubmissionPause]) -> list[dict]:
    fig_names = {f.id: f.fig_name for f in db.query(Fig).all()}
    farmer_names = {f.id: f"{f.first_name} {f.last_name}".strip()
                    for f in db.query(Farmer).all()}
    districts = {d.id: d.district_name for d in db.query(District).all()}
    return [_serialize(p, (fig_names if p.owner_type == "FIG" else farmer_names).get(p.owner_id),
                       districts.get(p.district_id)) for p in rows]


@router.get("")
def list_pauses(month: Optional[str] = None, owner_type: Optional[str] = None,
                active_only: bool = True,
                user: User = Depends(get_current_user), db: Session = Depends(get_session)):
    """Who is currently dormant. This is the District Admin's override surface, and the only
    place a solo farmer's dormancy is visible at all — the monthly grid lists FIGs, not
    individual farmers."""
    q = db.query(SubmissionPause)
    if active_only:
        q = q.filter(SubmissionPause.cancelled_at.is_(None))
    if owner_type:
        q = q.filter(SubmissionPause.owner_type == owner_type)
    if month:
        q = q.filter(SubmissionPause.from_month <= month, SubmissionPause.to_month >= month)

    if user.role == "DISTRICT_ADMIN":
        q = q.filter(SubmissionPause.district_id == active_district(user))
    elif user.role == "FIG_PRESIDENT":
        q = q.filter(SubmissionPause.owner_type == "FIG",
                     SubmissionPause.owner_id == (user.fig_id or ""))
    elif user.role == "FARMER":
        q = q.filter(SubmissionPause.owner_type == "FARMER",
                     SubmissionPause.owner_id == (user.farmer_id or ""))
    return _hydrate(db, q.order_by(SubmissionPause.from_month.desc()).all())


@router.get("/mine")
def my_pauses(user: User = Depends(require_roles("FIG_PRESIDENT", "FARMER")),
              db: Session = Depends(get_session)):
    owner_type, owner_id = ("FIG", user.fig_id) if user.role == "FIG_PRESIDENT" \
        else ("FARMER", user.farmer_id)
    rows = db.query(SubmissionPause).filter(
        SubmissionPause.owner_type == owner_type,
        SubmissionPause.owner_id == (owner_id or ""),
        SubmissionPause.cancelled_at.is_(None)).order_by(
        SubmissionPause.from_month.desc()).all()
    return _hydrate(db, rows)


@router.get("/reason-codes")
def reason_codes():
    return [{"code": c, "label": REASON_LABELS[c]} for c in REASON_CODES]


@router.post("")
def declare_pause(body: PauseIn,
                  user: User = Depends(require_roles("FIG_PRESIDENT", "FARMER", "DISTRICT_ADMIN")),
                  db: Session = Depends(get_session)):
    if body.reason_code not in REASON_CODES:
        raise HTTPException(400, f"reason_code must be one of {', '.join(REASON_CODES)}")
    if body.from_month > body.to_month:
        raise HTTPException(400, "The last month cannot be before the first")
    span = months_between(body.from_month, body.to_month)
    if span > MAX_PAUSE_MONTHS:
        raise HTTPException(
            400,
            f"A pause can run for at most {MAX_PAUSE_MONTHS} months, so it has to be renewed "
            f"deliberately rather than drifting — this one is {span}")

    _, district_id, owner_name = _owner(db, body.owner_type, body.owner_id)
    _assert_may_declare(db, user, body.owner_type, body.owner_id, district_id)

    clash = overlapping_pause(db, body.owner_type, body.owner_id, body.from_month, body.to_month)
    if clash:
        raise HTTPException(
            400, f"{owner_name} already has a pause covering {clash.from_month} to "
                 f"{clash.to_month} — cancel that one first")

    p = SubmissionPause(
        owner_type=body.owner_type, owner_id=body.owner_id, district_id=district_id,
        from_month=body.from_month, to_month=body.to_month,
        reason_code=body.reason_code, remarks=body.remarks,
        declared_by_user_id=user.id)
    db.add(p)
    db.commit()
    db.refresh(p)
    return _hydrate(db, [p])[0]


@router.post("/{pause_id}/cancel")
def cancel_pause(pause_id: str, body: PauseCancelIn,
                 user: User = Depends(require_roles("FIG_PRESIDENT", "FARMER", "DISTRICT_ADMIN")),
                 db: Session = Depends(get_session)):
    p = db.query(SubmissionPause).filter(SubmissionPause.id == pause_id).first()
    if not p:
        raise HTTPException(404, "Not found")
    if p.cancelled_at:
        raise HTTPException(400, "That pause has already been cancelled")
    _assert_may_declare(db, user, p.owner_type, p.owner_id, p.district_id)
    p.cancelled_at = _now()
    p.cancelled_by_user_id = user.id
    p.cancel_reason = body.cancel_reason
    db.commit()
    db.refresh(p)
    return _hydrate(db, [p])[0]

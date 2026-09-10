"""Farmers."""
from datetime import datetime, timezone, date
from typing import Optional
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from app.core.db import get_session
from app.core.deps import get_current_user, require_roles
from app.core.security import hash_password, DEFAULT_FARMER_PASSWORD
from app.core.aadhaar import (normalize_aadhaar, aadhaar_hash, aadhaar_fields, aadhaar_decrypt,
                              head_aadhaar_fields)
from app.models import (
    Farmer, User, FigMember, SilkTypeActivityProduct, Land, AssetInstance, AssetType,
    Fig, Meeting, FarmerSubmission, FarmerSubmissionCorrection, FarmerDraftEntry, _now,
    District, SericultureCircle, Caste, Religion, EducationLevel,
)
from app.schemas import (
    FarmerIn, FarmerUpdateIn, FarmerPasswordResetIn, FarmerSubmissionIn, FarmerSubmissionCorrectionIn,
    FarmerDraftIn,
)
from app.services.farmer_reports import apply_farmer_filters, fig_by_farmer, public_farmer_dict
from app.services.assets import next_asset_seq, asset_code
from app.services.meeting_reports import fp_submission_history_rows, _serialize_farmer_submission_detail
from app.services.notifications import create_notification
from app.services import farmer_bulk
from app.routers.lands import VALID_LAND_TYPES
from app.routers.meetings import _apply_yield_entries, _validate_entries_readonly
from app.core.scope import active_district
from app.services.submission_expectation import REASON_LABELS, active_pause, cancel_pause_for_activity

_PAGE_SIZES = {10, 20, 50, 100}

router = APIRouter(prefix="/farmers", tags=["farmers"])


class ActiveToggleIn(BaseModel):
    is_active: bool


def _fcode(seq: int) -> str:
    return f"SERI-FRM-{seq:06d}"


def _set_aadhaar(f: Farmer, digits: str) -> None:
    """Write the three derived columns; the raw digits are never stored."""
    for field, value in aadhaar_fields(digits).items():
        setattr(f, field, value)


def _aadhaar_digits_or_400(raw: str) -> str:
    try:
        return normalize_aadhaar(raw)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


# Relation of the farmer to the head of their family. A fixed list rather than a master
# table, matching how `gender` and `farmer_type` are already handled — promote it to a
# master if the Directorate ever needs to edit it without a deploy.
HEAD_RELATIONS = ("Self", "Spouse", "Son", "Daughter", "Father", "Mother",
                  "Brother", "Sister", "Other")


def _head_digits_or_400(relation: Optional[str], head_aadhaar_no: Optional[str],
                        own_digits: Optional[str]) -> str:
    """Resolve the head's Aadhaar digits, which are then hashed and discarded.

    When the relation is "Self" the head *is* the farmer, so their own number is reused
    rather than made the officer type the same 12 digits twice — and it guarantees the two
    hashes match, which is what lets a single-farmer household count as one family."""
    if relation not in HEAD_RELATIONS:
        raise HTTPException(400, f"Relation to head must be one of: {', '.join(HEAD_RELATIONS)}")
    if relation == "Self":
        if not own_digits:
            raise HTTPException(
                400, "The farmer's own Aadhaar is required when they are their own head of family")
        return own_digits
    if not head_aadhaar_no:
        raise HTTPException(400, "Head of family Aadhaar is required")
    return _aadhaar_digits_or_400(head_aadhaar_no)


def _require_output_staps(db: Session, stap_ids: list[str]) -> None:
    if not stap_ids:
        return
    n_output = db.query(SilkTypeActivityProduct).filter(
        SilkTypeActivityProduct.id.in_(stap_ids), SilkTypeActivityProduct.role == "OUTPUT",
    ).count()
    if n_output != len(set(stap_ids)):
        raise HTTPException(400, "A farmer's silk type / activity / product assignment must be an output stage, not an input")


def _next_farmer_seq(db: Session) -> int:
    """Codes must be >= 100001 and never end in 0.

    Pending session rows count too: the session is `autoflush=False`, so farmers added
    earlier in the same transaction are invisible to the query below. Without this a bulk
    import hands every farmer in the batch the same code and trips `farmer_code`'s unique
    constraint — the same trap `services/assets.py`'s next_asset_seq documents."""
    codes = [code for (code,) in db.query(Farmer.farmer_code).all()]
    codes += [obj.farmer_code for obj in db.new if isinstance(obj, Farmer)]
    max_num = 100000
    for code in codes:
        try:
            num = int(code.rsplit("-", 1)[-1])
        except (ValueError, AttributeError):
            continue
        max_num = max(max_num, num)
    candidate = max_num + 1
    while candidate % 10 == 0:
        candidate += 1
    return candidate


def _persist_farmer(db: Session, data: dict, aadhaar_digits: Optional[str],
                    created_by_user_id: str, head_digits: Optional[str] = None) -> Farmer:
    """Build the Farmer plus its login, lands and assets. Shared by the Register Farmer
    dialog and the bulk import so the two paths can never drift; the caller owns the
    commit, which is what lets a bulk import be all-or-nothing."""
    data = dict(data)
    land_rows = data.pop("lands", []) or []
    asset_rows = data.pop("assets", []) or []
    data.pop("aadhaar_no", None)  # write-only input — stored as the three derived columns below
    data.pop("head_aadhaar_no", None)  # likewise: hashed to a blind index, digits discarded
    farmer = Farmer(farmer_code=_fcode(_next_farmer_seq(db)), **data)
    if aadhaar_digits:
        _set_aadhaar(farmer, aadhaar_digits)
    if head_digits:
        for k, v in head_aadhaar_fields(head_digits).items():
            setattr(farmer, k, v)
    db.add(farmer)
    db.flush()
    db.add(User(
        mobile_no=farmer.mobile_no, password_hash=hash_password(DEFAULT_FARMER_PASSWORD),
        role="FARMER", farmer_id=farmer.id, district_id=farmer.district_id,
        name=f"{farmer.first_name} {farmer.last_name}".strip(),
    ))
    for land in land_rows:
        db.add(Land(farmer_id=farmer.id, **land))
    for asset in asset_rows:
        year = asset.get("acquisition_year")
        db.add(AssetInstance(
            asset_type_id=asset["asset_type_id"], owner_type="FARMER", owner_id=farmer.id,
            quantity=asset.get("quantity") or 1,
            acquisition_date=date(year, 1, 1) if year else None,
            acquisition_mode="SELF_DECLARED_AT_REGISTRATION",
            confidence="FARMER_SELF_DECLARED", created_by_user_id=created_by_user_id,
            asset_code=asset_code(next_asset_seq(db)),
        ))
    return farmer


# --- Bulk upload -----------------------------------------------------------------
# Registered above GET /farmers/{farmer_id}: FastAPI matches in declaration order, so a
# literal path defined later would be swallowed by the catch-all.

def _bulk_district(user: User) -> str:
    district_id = active_district(user)
    if not district_id:
        raise HTTPException(400, "No active district — pick one from the district switcher")
    return district_id


# An .xlsx/.xlsm is a ZIP; a real Excel 97-2003 .xls is an OLE2 compound file.
# Written as hex so the non-printable bytes survive any editing tool intact.
_ZIP_MAGIC = bytes.fromhex("504b0304")     # "PK" + 03 04
_OLE2_MAGIC = bytes.fromhex("d0cf11e0")


async def _read_upload(file: UploadFile) -> bytes:
    """Decide by content, never by filename.

    The filename is not trustworthy: Windows reports 8.3 short names, which truncate the
    extension to three characters, so a perfectly good
    "Farmer Registration - Bulk Upload Template.xlsx" arrives as "FARMER~1.XLS" and an
    extension check rejects it. Users can rename files too. The leading bytes cannot lie,
    and they let the error say something useful."""
    data = await file.read()
    if not data:
        raise HTTPException(400, "That file is empty")
    if data.startswith(_OLE2_MAGIC):
        raise HTTPException(400, "That is an older Excel format (.xls). Open it in Excel and "
                                 "use Save As → Excel Workbook (.xlsx), then upload again.")
    if not data.startswith(_ZIP_MAGIC):
        raise HTTPException(400, "That does not look like an Excel workbook — please upload the "
                                 "filled-in .xlsx template.")
    return data


@router.get("/bulk-template")
def bulk_template(user: User = Depends(require_roles("DISTRICT_ADMIN")),
                  db: Session = Depends(get_session)):
    content = farmer_bulk.build_template_xlsx(db, _bulk_district(user))
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition":
                 'attachment; filename="Farmer Registration - Bulk Upload Template.xlsx"'},
    )


@router.post("/bulk-validate")
async def bulk_validate(file: UploadFile = File(...),
                        user: User = Depends(require_roles("DISTRICT_ADMIN")),
                        db: Session = Depends(get_session)):
    """Dry run — parses and checks the sheet and writes absolutely nothing."""
    data = await _read_upload(file)
    ready, errors, sheet_errors = farmer_bulk.parse_and_validate(db, _bulk_district(user), data)
    return {"ready_count": len(ready), "error_count": len(errors),
            "errors": errors[:200], "sheet_errors": sheet_errors}


@router.post("/bulk-errors")
async def bulk_errors(file: UploadFile = File(...),
                      user: User = Depends(require_roles("DISTRICT_ADMIN")),
                      db: Session = Depends(get_session)):
    data = await _read_upload(file)
    _, errors, sheet_errors = farmer_bulk.parse_and_validate(db, _bulk_district(user), data)
    return Response(
        content=farmer_bulk.errors_to_xlsx(errors, sheet_errors),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="bulk-upload-errors.xlsx"'},
    )


@router.post("/bulk-import")
async def bulk_import(file: UploadFile = File(...),
                      user: User = Depends(require_roles("DISTRICT_ADMIN")),
                      db: Session = Depends(get_session)):
    """Re-validates against current data, then creates every farmer in one transaction.

    The client re-posts the same file rather than the server holding parsed rows behind a
    token: this app keeps no server-side session state, and re-checking at commit time
    also catches a mobile someone else registered since the preview."""
    data = await _read_upload(file)
    district_id = _bulk_district(user)
    ready, errors, sheet_errors = farmer_bulk.parse_and_validate(db, district_id, data)
    if sheet_errors or errors:
        raise HTTPException(400, "The file still has errors — re-check the preview before importing")
    if not ready:
        raise HTTPException(400, "There are no farmers to import in that file")

    created = []
    try:
        for payload in ready:
            aadhaar_digits = payload.get("aadhaar_no")
            # Already normalized and cross-checked by the sheet validator, so it is passed
            # straight through rather than re-resolved here.
            head_digits = payload.get("head_aadhaar_no")
            farmer = _persist_farmer(db, payload, aadhaar_digits, user.id, head_digits)
            created.append(farmer)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(400, "The import clashed with existing data and was rolled back — "
                                 "nothing was saved. Re-run the preview and try again.")
    return {"imported": len(created),
            "farmer_codes": [f.farmer_code for f in created]}


@router.post("")
def create_farmer(body: FarmerIn, user: User = Depends(require_roles("DISTRICT_ADMIN")),
                  db: Session = Depends(get_session)):
    if user.role == "DISTRICT_ADMIN" and body.district_id != active_district(user):
        raise HTTPException(403, "District scope mismatch")
    if db.query(Farmer).filter(Farmer.mobile_no == body.mobile_no).first():
        raise HTTPException(400, "Mobile already registered")
    if db.query(User).filter(User.mobile_no == body.mobile_no).first():
        raise HTTPException(400, "Mobile already registered")
    aadhaar_digits = None
    if body.aadhaar_no:
        aadhaar_digits = _aadhaar_digits_or_400(body.aadhaar_no)
        if db.query(Farmer).filter(Farmer.aadhaar_hash == aadhaar_hash(aadhaar_digits)).first():
            raise HTTPException(400, "Aadhaar already registered")
    # Head of family is mandatory. No duplicate check here, unlike the farmer's own Aadhaar —
    # several farmers sharing one head is exactly what identifies them as a single household.
    head_digits = _head_digits_or_400(body.head_relation, body.head_aadhaar_no, aadhaar_digits)
    _require_output_staps(db, body.stap_ids)
    for land in body.lands:
        if land.land_type not in VALID_LAND_TYPES:
            raise HTTPException(400, f"Invalid land_type: {land.land_type}")
    # Self-declared assets are an eligibility-screening snapshot, so they must reference a real
    # catalog entry — but a FIG-level shared asset can never be owned by an individual farmer.
    asset_types = {}
    if body.assets:
        asset_types = {t.id: t for t in db.query(AssetType).filter(
            AssetType.id.in_([a.asset_type_id for a in body.assets])).all()}
        for asset in body.assets:
            at = asset_types.get(asset.asset_type_id)
            if not at:
                raise HTTPException(400, f"Unknown asset type: {asset.asset_type_id}")
            if at.ownership_level == "FIG":
                raise HTTPException(400, f"'{at.name}' is a FIG-level shared asset — it cannot be declared for an individual farmer")

    farmer = _persist_farmer(db, body.model_dump(), aadhaar_digits, user.id, head_digits)
    db.commit()
    db.refresh(farmer)
    return {"id": farmer.id, "farmer_code": farmer.farmer_code}


@router.get("")
def list_farmers(
    q: Optional[str] = None,
    district_id: Optional[str] = None,
    seri_circle_id: Optional[str] = None,
    unassigned: bool = False,
    limit: int = Query(100, le=500),
    gender: Optional[str] = None,
    education_level_id: Optional[str] = None,
    caste_id: Optional[str] = None,
    religion_id: Optional[str] = None,
    experience_min: Optional[int] = None,
    experience_max: Optional[int] = None,
    has_bank_details: Optional[bool] = None,
    is_active: Optional[bool] = None,
    has_fig: Optional[bool] = None,
    page: Optional[int] = Query(None, ge=1),
    page_size: Optional[int] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
):
    query = db.query(Farmer)
    if user.role == "DISTRICT_ADMIN":
        query = query.filter(Farmer.district_id == active_district(user))
    elif user.role == "FIG_PRESIDENT":
        member_ids = [m.farmer_id for m in db.query(FigMember).filter(
            FigMember.fig_id == user.fig_id, FigMember.is_active).all()]
        query = query.filter(Farmer.id.in_(member_ids or [""]))
    if district_id and user.role == "STATE_ADMIN":
        query = query.filter(Farmer.district_id == district_id)
    if seri_circle_id:
        query = query.filter(Farmer.seri_circle_id == seri_circle_id)
    if unassigned:
        active_member_ids = [m.farmer_id for m in db.query(FigMember).filter(FigMember.is_active).all()]
        if active_member_ids:
            query = query.filter(~Farmer.id.in_(active_member_ids))
    if q:
        like = f"%{q}%"
        query = query.filter(or_(
            Farmer.first_name.ilike(like), Farmer.last_name.ilike(like),
            Farmer.mobile_no.like(like), Farmer.farmer_code.ilike(like),
        ))
    query = apply_farmer_filters(
        query, gender=gender, education_level_id=education_level_id, caste_id=caste_id, religion_id=religion_id,
        experience_min=experience_min, experience_max=experience_max,
        has_bank_details=has_bank_details, is_active=is_active, has_fig=has_fig,
    )
    query = query.order_by(Farmer.created_at.desc())

    # Only opt-in via `page` triggers the new paginated {items,total} shape; omitting it
    # preserves the exact legacy flat-array contract relied on by yields/figs/lands/
    # schemes-beneficiaries pages, none of which ever pass `page`.
    if page is None:
        return [public_farmer_dict(r) for r in query.limit(limit).all()]
    size = page_size or 20
    if size not in _PAGE_SIZES:
        raise HTTPException(400, "page_size must be one of 10, 20, 50, 100")
    total = query.count()
    rows = query.offset((page - 1) * size).limit(size).all()
    fig_map = fig_by_farmer(db, [r.id for r in rows])
    items = [
        {**public_farmer_dict(r), "fig_id": fig_map[r.id].id if r.id in fig_map else None,
         "fig_name": fig_map[r.id].fig_name if r.id in fig_map else None}
        for r in rows
    ]
    return {"items": items, "total": total}


@router.get("/me")
def get_own_farmer(user: User = Depends(require_roles("FARMER")), db: Session = Depends(get_session)):
    f = db.query(Farmer).filter(Farmer.id == user.farmer_id).first()
    if not f:
        raise HTTPException(404, "Farmer profile not found")
    member = db.query(FigMember).filter(FigMember.farmer_id == f.id, FigMember.is_active).first()
    fig = db.query(Fig).filter(Fig.id == member.fig_id).first() if member else None
    data = public_farmer_dict(f)
    data["fig_id"] = fig.id if fig else None
    data["fig_name"] = fig.fig_name if fig else None
    data["fig_code"] = fig.fig_code if fig else None
    # The ONE place the real Aadhaar is decrypted — a farmer viewing their own record.
    data["aadhaar_full"] = aadhaar_decrypt(f.aadhaar_enc) if f.aadhaar_enc else None
    # Resolved display names so the My Profile page never renders raw UUIDs.
    def _name(model, col, fk):
        row = db.query(model).filter(model.id == fk).first() if fk else None
        return getattr(row, col) if row else None
    data["district_name"] = _name(District, "district_name", f.district_id)
    data["circle_name"] = _name(SericultureCircle, "circle_name", f.seri_circle_id)
    data["caste_name"] = _name(Caste, "caste_name", f.caste_id)
    data["religion_name"] = _name(Religion, "religion_name", f.religion_id)
    data["education_level_name"] = _name(EducationLevel, "education_level_name", f.education_level_id)
    return data


@router.get("/me/summary")
def get_own_summary(user: User = Depends(require_roles("FARMER")), db: Session = Depends(get_session)):
    f = db.query(Farmer).filter(Farmer.id == user.farmer_id).first()
    if not f:
        raise HTTPException(404, "Farmer profile not found")
    member = db.query(FigMember).filter(FigMember.farmer_id == f.id, FigMember.is_active).first()
    fig = db.query(Fig).filter(Fig.id == member.fig_id).first() if member else None
    current_month = datetime.now(timezone.utc).strftime("%Y-%m")
    has_draft_this_month = False
    if fig:
        submitted_this_month = db.query(Meeting).filter(
            Meeting.fig_id == fig.id, Meeting.meeting_month == current_month).first() is not None
        has_draft_this_month = db.query(FarmerDraftEntry).filter(
            FarmerDraftEntry.farmer_id == f.id, FarmerDraftEntry.draft_month == current_month).first() is not None
    else:
        submitted_this_month = db.query(FarmerSubmission).filter(
            FarmerSubmission.farmer_id == f.id, FarmerSubmission.submission_month == current_month).first() is not None
    land_count = db.query(Land).filter(Land.farmer_id == f.id).count()
    lands_needing_gps = db.query(Land).filter(
        Land.farmer_id == f.id, Land.gps_verified == "Not Submitted").count()
    asset_count = db.query(AssetInstance).filter(
        AssetInstance.owner_type == "FARMER", AssetInstance.owner_id == f.id).count()
    # A FIG member's obligation is their FIG's; a solo farmer's is their own.
    pause = active_pause(db, "FIG", fig.id, current_month) if fig         else active_pause(db, "FARMER", f.id, current_month)
    return {
        "fig_id": fig.id if fig else None, "fig_name": fig.fig_name if fig else None,
        "has_draft_this_month": has_draft_this_month,
        "submission_expected": pause is None,
        "pause": {"id": pause.id, "to_month": pause.to_month,
                  "reason_label": REASON_LABELS.get(pause.reason_code, pause.reason_code)}
                 if pause else None,
        "fig_code": fig.fig_code if fig else None,
        "current_month": current_month, "submitted_this_month": submitted_this_month,
        "land_count": land_count, "lands_needing_gps": lands_needing_gps, "asset_count": asset_count,
    }


@router.get("/me/meetings")
def get_own_meetings(user: User = Depends(require_roles("FARMER")), db: Session = Depends(get_session)):
    member = db.query(FigMember).filter(FigMember.farmer_id == user.farmer_id, FigMember.is_active).first()
    if not member:
        return []
    return fp_submission_history_rows(db, member.fig_id)


def _next_submission_seq(db: Session) -> int:
    last = db.query(FarmerSubmission.submission_code).order_by(FarmerSubmission.submission_code.desc()).first()
    if not last:
        return 1
    try:
        return int(last[0].rsplit("-", 1)[-1]) + 1
    except (ValueError, AttributeError):
        return 1


@router.post("/me/submissions")
def create_own_submission(body: FarmerSubmissionIn, user: User = Depends(require_roles("FARMER")),
                          db: Session = Depends(get_session)):
    if db.query(FigMember).filter(FigMember.farmer_id == user.farmer_id, FigMember.is_active).first():
        raise HTTPException(400, "FIG members submit via their FIG President's monthly meeting, not directly")
    if db.query(FarmerSubmission).filter(
        FarmerSubmission.farmer_id == user.farmer_id, FarmerSubmission.submission_month == body.submission_month
    ).first():
        raise HTTPException(400, "You have already submitted for this month")

    seq = _next_submission_seq(db)
    submission = FarmerSubmission(
        farmer_id=user.farmer_id, submission_code=f"SERI-SUB-{seq:06d}",
        submission_month=body.submission_month,
    )
    db.add(submission)
    db.flush()

    entries = [{**e, "farmer_id": user.farmer_id} for e in body.entries]
    created = _apply_yield_entries(db, entries, yield_month=body.submission_month,
                                   fig_id=None, farmer_submission_id=submission.id,
                                   entered_by_user_id=user.id, entered_by_role=user.role)
    # Submitting is itself evidence of activity, so it ends any declared dormancy covering
    # this month rather than being rejected by it. Rejecting would be the wrong lesson: the
    # point of the feature is to remove friction, not add a new way to be blocked.
    cancel_pause_for_activity(db, "FARMER", user.farmer_id, body.submission_month,
                              f"Superseded by a submission for {body.submission_month}", user.id)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(400, "Duplicate yield for same activity-product/month")
    return {"id": submission.id, "submission_code": submission.submission_code, "entries_count": len(created)}


@router.get("/me/submissions")
def list_own_submissions(page: int = Query(1, ge=1), page_size: Optional[int] = None,
                         user: User = Depends(require_roles("FARMER")), db: Session = Depends(get_session)):
    q = db.query(FarmerSubmission).filter(FarmerSubmission.farmer_id == user.farmer_id) \
        .order_by(FarmerSubmission.submission_month.desc())
    size = page_size or 20
    if size not in _PAGE_SIZES:
        raise HTTPException(400, "page_size must be one of 10, 20, 50, 100")
    total = q.count()
    rows = q.offset((page - 1) * size).limit(size).all()
    return {"items": rows, "total": total}


@router.get("/me/submissions/{submission_id}")
def get_own_submission_detail(submission_id: str, user: User = Depends(require_roles("FARMER")),
                              db: Session = Depends(get_session)):
    submission = db.query(FarmerSubmission).filter(
        FarmerSubmission.id == submission_id, FarmerSubmission.farmer_id == user.farmer_id).first()
    if not submission:
        raise HTTPException(404, "Not found")
    return _serialize_farmer_submission_detail(db, submission)


@router.post("/me/submissions/{submission_id}/resubmit")
def resubmit_own_submission(submission_id: str, body: FarmerSubmissionCorrectionIn,
                            user: User = Depends(require_roles("FARMER")), db: Session = Depends(get_session)):
    submission = db.query(FarmerSubmission).filter(
        FarmerSubmission.id == submission_id, FarmerSubmission.farmer_id == user.farmer_id).first()
    if not submission:
        raise HTTPException(404, "Not found")
    if db.query(FarmerSubmissionCorrection).filter(
        FarmerSubmissionCorrection.farmer_submission_id == submission_id,
        FarmerSubmissionCorrection.status == "PENDING",
    ).first():
        raise HTTPException(400, "A resubmission is already pending review for this submission")

    entries = [{**e, "farmer_id": user.farmer_id} for e in body.entries]
    _validate_entries_readonly(db, {user.farmer_id}, entries)

    correction = FarmerSubmissionCorrection(
        farmer_submission_id=submission_id, farmer_id=user.farmer_id, submitted_by_user_id=user.id,
        payload={"entries": entries},
    )
    db.add(correction)

    farmer = db.query(Farmer).filter(Farmer.id == user.farmer_id).first()
    da_ids = [u.id for u in db.query(User).filter(
        User.role == "DISTRICT_ADMIN", User.district_id == farmer.district_id, User.is_active).all()] if farmer else []
    if da_ids:
        create_notification(
            db, user, "Farmer resubmission pending review",
            f"{farmer.first_name} {farmer.last_name} submitted a correction for {submission.submission_month} — please review.",
            "SELECTED_DA", recipient_ids=da_ids,
        )
    db.commit()
    return {"correction_id": correction.id, "status": correction.status}


@router.post("/me/drafts")
def upsert_own_draft(body: FarmerDraftIn, user: User = Depends(require_roles("FARMER")),
                     db: Session = Depends(get_session)):
    member = db.query(FigMember).filter(FigMember.farmer_id == user.farmer_id, FigMember.is_active).first()
    if not member:
        raise HTTPException(400, "Only FIG members save a draft — a solo farmer submits directly")
    draft = db.query(FarmerDraftEntry).filter(
        FarmerDraftEntry.farmer_id == user.farmer_id, FarmerDraftEntry.draft_month == body.draft_month).first()
    if draft:
        draft.payload = {"entries": body.entries}
        draft.updated_at = _now()
    else:
        draft = FarmerDraftEntry(
            farmer_id=user.farmer_id, fig_id=member.fig_id, draft_month=body.draft_month,
            payload={"entries": body.entries},
        )
        db.add(draft)
    db.commit()
    return {"ok": True}


@router.get("/me/drafts")
def get_own_draft(month: str, user: User = Depends(require_roles("FARMER")), db: Session = Depends(get_session)):
    draft = db.query(FarmerDraftEntry).filter(
        FarmerDraftEntry.farmer_id == user.farmer_id, FarmerDraftEntry.draft_month == month).first()
    if not draft:
        return None
    return {"draft_month": draft.draft_month, "entries": draft.payload.get("entries") or [], "updated_at": draft.updated_at}


@router.get("/transfer-lookup")
def transfer_lookup(aadhaar: str, user: User = Depends(require_roles("DISTRICT_ADMIN")),
                    db: Session = Depends(get_session)):
    """Find a farmer anywhere in the state by Aadhaar, so a receiving District Admin can pull
    them across. Reuses the blind index already used for duplicate detection.

    Returns the minimum needed to confirm it is the right person — name, code, current
    district, status — and nothing else. A farmer who is still active cannot be pulled: their
    current District Admin has to deactivate them first, which is what keeps a transfer
    deliberate at both ends rather than something one side can do unilaterally."""
    digits = _aadhaar_digits_or_400(aadhaar)
    f = db.query(Farmer).filter(Farmer.aadhaar_hash == aadhaar_hash(digits)).first()
    if not f:
        raise HTTPException(404, "No farmer is registered with that Aadhaar")
    district = db.query(District).filter(District.id == f.district_id).first()
    here = f.district_id == active_district(user)
    return {
        "farmer_id": f.id, "farmer_code": f.farmer_code,
        "name": " ".join(filter(None, [f.first_name, f.middle_name, f.last_name])),
        "district_name": district.district_name if district else None,
        "is_active": f.is_active, "in_your_district": here,
        "can_pull": (not f.is_active) and not here,
        "reason": ("They are already in your district" if here else
                   f"Still active in {district.district_name if district else 'their district'} — "
                   f"that District Admin must deactivate them first" if f.is_active else None),
    }


@router.get("/{farmer_id}")
def get_farmer(farmer_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_session)):
    f = db.query(Farmer).filter(Farmer.id == farmer_id).first()
    if not f:
        raise HTTPException(404, "Not found")
    # Previously unscoped — any authenticated user of any role could fetch any farmer's
    # full record by id. Mirrors list_farmers' existing scoping ladder.
    if user.role == "DISTRICT_ADMIN" and f.district_id != active_district(user):
        raise HTTPException(403, "District scope mismatch")
    if user.role == "FIG_PRESIDENT" and not db.query(FigMember).filter(
            FigMember.fig_id == user.fig_id, FigMember.farmer_id == f.id, FigMember.is_active).first():
        raise HTTPException(403, "FIG scope mismatch")
    if user.role == "FARMER" and f.id != user.farmer_id:
        raise HTTPException(403, "Not your record")
    return public_farmer_dict(f)


@router.patch("/{farmer_id}")
def update_farmer(farmer_id: str, body: FarmerUpdateIn,
                  user: User = Depends(require_roles("DISTRICT_ADMIN")),
                  db: Session = Depends(get_session)):
    f = db.query(Farmer).filter(Farmer.id == farmer_id).first()
    if not f:
        raise HTTPException(404, "Not found")
    if user.role == "DISTRICT_ADMIN" and f.district_id != active_district(user):
        raise HTTPException(403, "District scope mismatch")
    data = body.model_dump(exclude_unset=True)
    login = None
    if data.get("mobile_no") and data["mobile_no"] != f.mobile_no:
        if db.query(Farmer).filter(Farmer.mobile_no == data["mobile_no"], Farmer.id != farmer_id).first():
            raise HTTPException(400, "Mobile already registered")
        if db.query(User).filter(User.mobile_no == data["mobile_no"]).first():
            raise HTTPException(400, "Mobile already registered")
        login = db.query(User).filter(User.farmer_id == farmer_id).first()
        if login:
            login.mobile_no = data["mobile_no"]
    # Absent, None, or "" all mean "leave the Aadhaar unchanged" — the edit form PATCHes the
    # whole record, so an untouched masked field must never overwrite the stored value. There
    # is deliberately no clear-to-empty path.
    aadhaar_raw = data.pop("aadhaar_no", None)
    aadhaar_digits = None
    if aadhaar_raw:
        aadhaar_digits = _aadhaar_digits_or_400(aadhaar_raw)
        new_hash = aadhaar_hash(aadhaar_digits)
        if new_hash != f.aadhaar_hash and db.query(Farmer).filter(
                Farmer.aadhaar_hash == new_hash, Farmer.id != farmer_id).first():
            raise HTTPException(400, "Aadhaar already registered")
    # Same rule for the head's Aadhaar: an untouched masked field must not clobber the hash.
    # The head is only recomputed when the officer actually supplies digits, or when the
    # relation is changed to "Self" (which re-points the head at the farmer themselves).
    head_raw = data.pop("head_aadhaar_no", None)
    new_relation = data.get("head_relation")
    if new_relation is not None and new_relation not in HEAD_RELATIONS:
        raise HTTPException(400, f"Relation to head must be one of: {', '.join(HEAD_RELATIONS)}")
    head_digits = None
    if head_raw:
        head_digits = _aadhaar_digits_or_400(head_raw)
    elif new_relation == "Self" and f.head_relation != "Self":
        own = aadhaar_digits or (aadhaar_decrypt(f.aadhaar_enc) if f.aadhaar_enc else None)
        if not own:
            raise HTTPException(
                400, "The farmer's own Aadhaar is required when they are their own head of family")
        head_digits = own
    if "stap_ids" in data:
        _require_output_staps(db, data["stap_ids"])
    for k, v in data.items():
        setattr(f, k, v)
    if aadhaar_digits:
        _set_aadhaar(f, aadhaar_digits)
        # Keeping the farmer as their own head means the two hashes must stay in step,
        # otherwise changing their Aadhaar would silently split them into a new family.
        if f.head_relation == "Self" and not head_digits:
            head_digits = aadhaar_digits
    if head_digits:
        for k, v in head_aadhaar_fields(head_digits).items():
            setattr(f, k, v)
    f.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(f)
    return public_farmer_dict(f)


def deactivation_blocker(db: Session, farmer_id: str) -> Optional[str]:
    """Why this farmer cannot be deactivated right now, or None if they can.

    Returned as a message rather than raised so the UI can grey the toggle out and explain
    why up front, instead of the officer discovering it from a 400 after clicking."""
    from app.routers.figs import active_member_count, min_fig_members  # circular at module level

    m = (db.query(FigMember).join(Fig, Fig.id == FigMember.fig_id)
         .filter(FigMember.farmer_id == farmer_id, FigMember.is_active).first())
    if not m:
        return None
    fig = db.query(Fig).filter(Fig.id == m.fig_id).first()
    fig_name = fig.fig_name if fig else "their FIG"
    if m.role == "President":
        return (f"This farmer is the President of {fig_name}. Assign the presidency to another "
                f"member first, then deactivate them.")
    minimum = min_fig_members(db)
    if active_member_count(db, m.fig_id) <= minimum:
        return (f"{fig_name} is already at the minimum of {minimum} member(s). Add a replacement "
                f"member first, then deactivate this farmer.")
    return None


@router.get("/{farmer_id}/deactivation-check")
def check_deactivation(farmer_id: str, user: User = Depends(require_roles("DISTRICT_ADMIN")),
                       db: Session = Depends(get_session)):
    f = db.query(Farmer).filter(Farmer.id == farmer_id).first()
    if not f:
        raise HTTPException(404, "Not found")
    if f.district_id != active_district(user):
        raise HTTPException(403, "District scope mismatch")
    reason = deactivation_blocker(db, farmer_id)
    return {"can_deactivate": reason is None, "reason": reason}


@router.patch("/{farmer_id}/active")
def toggle_farmer(farmer_id: str, body: ActiveToggleIn,
                  user: User = Depends(require_roles("DISTRICT_ADMIN")),
                  db: Session = Depends(get_session)):
    f = db.query(Farmer).filter(Farmer.id == farmer_id).first()
    if not f:
        raise HTTPException(404, "Not found")
    if f.district_id != active_district(user):
        raise HTTPException(403, "District scope mismatch")

    login = db.query(User).filter(User.farmer_id == farmer_id).first()
    if not body.is_active:
        reason = deactivation_blocker(db, farmer_id)
        if reason:
            raise HTTPException(400, reason)
        # Deactivation has to actually stop the farmer working, or it means nothing: the login
        # is disabled, and the membership row goes with it so the FIG's strength really drops.
        db.query(FigMember).filter(FigMember.farmer_id == farmer_id, FigMember.is_active).update(
            {"is_active": False, "exit_date": datetime.now(timezone.utc)},
            synchronize_session=False)
        if login:
            login.is_active = False
    elif login:
        # Reactivation restores the login but deliberately NOT FIG membership — rejoining a
        # FIG is an explicit act in FIG Management, subject to its own rules.
        login.is_active = True

    f.is_active = body.is_active
    db.commit()
    return {"ok": True, "is_active": f.is_active}


class FarmerTransferIn(BaseModel):
    seri_circle_id: str


@router.post("/{farmer_id}/transfer")
def transfer_farmer(farmer_id: str, body: FarmerTransferIn,
                    user: User = Depends(require_roles("DISTRICT_ADMIN")),
                    db: Session = Depends(get_session)):
    """Pull a deactivated farmer into a circle in the caller's own district, and reactivate.

    `farmer_code` is deliberately untouched — it identifies the person for the life of their
    record, so their history, land and assets follow them rather than being re-keyed. Past
    production keeps the district it was submitted under, which is correct for reporting."""
    f = db.query(Farmer).filter(Farmer.id == farmer_id).first()
    if not f:
        raise HTTPException(404, "Not found")
    if f.is_active:
        raise HTTPException(400, "This farmer is still active. Their current District Admin "
                                 "must deactivate them before they can be transferred.")
    target = active_district(user)
    circle = db.query(SericultureCircle).filter(
        SericultureCircle.id == body.seri_circle_id,
        SericultureCircle.district_id == target).first()
    if not circle:
        raise HTTPException(400, "That Sericulture Circle is not in your district")

    f.district_id = target
    f.seri_circle_id = circle.id
    f.is_active = True
    f.updated_at = datetime.now(timezone.utc)
    login = db.query(User).filter(User.farmer_id == farmer_id).first()
    if login:
        login.district_id = target
        login.is_active = True
    db.commit()
    return {"ok": True, "farmer_code": f.farmer_code, "seri_circle_id": circle.id}


@router.post("/{farmer_id}/reset-password")
def reset_farmer_password(farmer_id: str, body: FarmerPasswordResetIn,
                          user: User = Depends(require_roles("STATE_ADMIN", "DISTRICT_ADMIN")),
                          db: Session = Depends(get_session)):
    f = db.query(Farmer).filter(Farmer.id == farmer_id).first()
    if not f:
        raise HTTPException(404, "Not found")
    if user.role == "DISTRICT_ADMIN" and f.district_id != active_district(user):
        raise HTTPException(403, "District scope mismatch")
    login = db.query(User).filter(User.farmer_id == farmer_id).first()
    if not login:
        raise HTTPException(400, "This farmer does not have a login account yet")
    if len(body.password) < 6:
        raise HTTPException(400, "Password must be at least 6 characters")
    login.password_hash = hash_password(body.password)
    db.commit()
    return {"ok": True}

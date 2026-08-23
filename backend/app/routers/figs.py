"""FIGs and members."""
from datetime import datetime, timezone
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, or_
from sqlalchemy.orm import Session
from app.core.db import get_session
from app.core.security import hash_password, DEFAULT_FARMER_PASSWORD
from app.core.deps import get_current_user, require_roles
from datetime import date
from app.models import FigActivity, Activity, Fig, FigMember, Farmer, User, SilkTypeActivityProduct, FigSettings, AssetType, AssetInstance
from app.schemas import FigIn, FigMemberIn, PresidentSetIn, FigUpdateIn
from app.services.fig_reports import apply_fig_filters, member_names_by_fig
from app.services.assets import next_asset_seq, asset_code
from app.core.scope import active_district

_PAGE_SIZES = {10, 20, 50, 100}

router = APIRouter(prefix="/figs", tags=["figs"])


class ActiveToggleIn(BaseModel):
    is_active: bool


def _gcode(seq: int) -> str:
    return f"SERI-FIG-{seq:05d}"


def _next_fig_seq(db: Session) -> int:
    # Codes must be >= 10001 and never end in 0.
    max_num = 10000
    for (code,) in db.query(Fig.fig_code).all():
        try:
            num = int(code.rsplit("-", 1)[-1])
        except (ValueError, AttributeError):
            continue
        max_num = max(max_num, num)
    candidate = max_num + 1
    while candidate % 10 == 0:
        candidate += 1
    return candidate


def _activity_ids_by_fig(db: Session, fig_ids: list[str]) -> dict[str, list[str]]:
    """Batch-loaded so a list of FIGs costs one query, not one per row."""
    out: dict[str, list[str]] = {}
    for fa in db.query(FigActivity).filter(FigActivity.fig_id.in_(fig_ids or [""])).all():
        out.setdefault(fa.fig_id, []).append(fa.activity_id)
    return out


def _member_activity_ids(db: Session, farmer_ids: list[str]) -> set[str]:
    """Activities the given farmers actually perform, via their STAP assignments."""
    stap_ids: set[str] = set()
    for f in db.query(Farmer).filter(Farmer.id.in_(farmer_ids or [""])).all():
        stap_ids.update(f.stap_ids or [])
    if not stap_ids:
        return set()
    return {r.activity_id for r in db.query(SilkTypeActivityProduct).filter(
        SilkTypeActivityProduct.id.in_(stap_ids)).all()}


def _validate_fig_activities(db: Session, silk_type_id: str, activity_ids: list[str],
                             member_ids: list[str]) -> list[str]:
    """A FIG runs one silk type, and only activities its own members actually perform.

    Both rules are enforced here rather than only in the form: the UI greys out the other
    silk types and lists only the members' activities, but neither survives a direct API call.
    """
    wanted = [a for i, a in enumerate(activity_ids or []) if a and a not in activity_ids[:i]]
    if not wanted:
        raise HTTPException(400, "Select at least one activity")

    rows = db.query(SilkTypeActivityProduct).filter(
        SilkTypeActivityProduct.activity_id.in_(wanted),
        SilkTypeActivityProduct.role == "OUTPUT").all()
    silk_of: dict[str, set[str]] = {}
    for r in rows:
        silk_of.setdefault(r.activity_id, set()).add(r.silk_type_id)

    for a in wanted:
        if a not in silk_of:
            raise HTTPException(400, "One or more activities are not mapped to any product")
        if silk_type_id not in silk_of[a]:
            raise HTTPException(400, "All activities must belong to the FIG's silk type")

    performed = _member_activity_ids(db, member_ids)
    missing = [a for a in wanted if a not in performed]
    if missing:
        names = {x.id: x.activity_name for x in db.query(Activity).filter(Activity.id.in_(missing)).all()}
        raise HTTPException(
            400, "None of the selected members perform: " +
                 ", ".join(names.get(a, a) for a in missing))
    return wanted


def _set_fig_activities(db: Session, fig_id: str, activity_ids: list[str]) -> None:
    db.query(FigActivity).filter(FigActivity.fig_id == fig_id).delete(synchronize_session=False)
    for a in activity_ids:
        db.add(FigActivity(fig_id=fig_id, activity_id=a))


@router.post("")
def create_fig(body: FigIn, user: User = Depends(require_roles("DISTRICT_ADMIN")),
               db: Session = Depends(get_session)):
    if user.role == "DISTRICT_ADMIN" and body.district_id != active_district(user):
        raise HTTPException(403, "District scope mismatch")
    min_members = min_fig_members(db)
    if len(body.member_ids) < min_members:
        raise HTTPException(400, f"At least {min_members} member(s) required to register a FIG")
    dupes = db.query(FigMember).filter(FigMember.farmer_id.in_(body.member_ids), FigMember.is_active).all()
    if dupes:
        raise HTTPException(400, "One or more selected farmers are already in an active FIG")
    # Self-declared assets are an eligibility-screening snapshot, so they must reference a real
    # catalog entry — but an individually-owned asset type can never be declared for a FIG.
    asset_types = {}
    if body.assets:
        asset_types = {t.id: t for t in db.query(AssetType).filter(
            AssetType.id.in_([a.asset_type_id for a in body.assets])).all()}
        for asset in body.assets:
            at = asset_types.get(asset.asset_type_id)
            if not at:
                raise HTTPException(400, f"Unknown asset type: {asset.asset_type_id}")
            if at.ownership_level == "INDIVIDUAL":
                raise HTTPException(400, f"'{at.name}' is an individually-owned asset — it cannot be declared for a FIG")

    activity_ids = _validate_fig_activities(
        db, body.silk_type_id, body.activity_ids, body.member_ids)

    seq = _next_fig_seq(db)
    data = body.model_dump()
    data.pop("member_ids")
    data.pop("activity_ids", None)
    asset_rows = data.pop("assets")
    fig = Fig(fig_code=_gcode(seq), **data)
    db.add(fig)
    db.flush()  # assign fig.id before creating members/activities/assets, same transaction
    _set_fig_activities(db, fig.id, activity_ids)
    for farmer_id in body.member_ids:
        db.add(FigMember(fig_id=fig.id, farmer_id=farmer_id))
    for asset in asset_rows:
        year = asset.get("acquisition_year")
        db.add(AssetInstance(
            asset_code=asset_code(next_asset_seq(db)),
            asset_type_id=asset["asset_type_id"], owner_type="FIG", owner_id=fig.id,
            quantity=asset.get("quantity") or 1,
            acquisition_date=date(year, 1, 1) if year else None,
            acquisition_mode="SELF_DECLARED_AT_REGISTRATION",
            confidence="FARMER_SELF_DECLARED", created_by_user_id=user.id,
        ))
    db.commit()
    db.refresh(fig)
    return {"id": fig.id, "fig_code": fig.fig_code}


@router.get("")
def list_figs(
    q: Optional[str] = None,
    district_id: Optional[str] = None,
    seri_circle_id: Optional[str] = None,
    stap_id: Optional[str] = None,
    formation_date_from: Optional[str] = None,
    formation_date_to: Optional[str] = None,
    is_active: Optional[bool] = None,
    all: bool = False,
    page: Optional[int] = Query(None, ge=1),
    page_size: Optional[int] = None,
    user: User = Depends(get_current_user), db: Session = Depends(get_session),
):
    query = db.query(Fig)
    if not all:
        query = query.filter(Fig.is_active)
    if user.role == "DISTRICT_ADMIN":
        query = query.filter(Fig.district_id == active_district(user))
    elif user.role == "FIG_PRESIDENT":
        query = query.filter(Fig.id == user.fig_id)
    elif district_id:
        query = query.filter(Fig.district_id == district_id)
    if seri_circle_id:
        query = query.filter(Fig.seri_circle_id == seri_circle_id)
    if q:
        like = f"%{q}%"
        member_match = db.query(FigMember.fig_id).join(Farmer, Farmer.id == FigMember.farmer_id).filter(
            FigMember.is_active,
            or_(Farmer.farmer_code.ilike(like), Farmer.mobile_no.like(like),
                Farmer.first_name.ilike(like), Farmer.last_name.ilike(like)),
        ).scalar_subquery()
        query = query.filter(or_(Fig.fig_code.ilike(like), Fig.fig_name.ilike(like), Fig.id.in_(member_match)))
    query = apply_fig_filters(query, stap_id=stap_id, formation_date_from=formation_date_from,
                              formation_date_to=formation_date_to, is_active=is_active)
    query = query.order_by(Fig.created_at.desc())

    def _rows_with_members(figs: list[Fig]) -> list[dict]:
        fig_ids = [f.id for f in figs]
        counts = dict(db.query(FigMember.fig_id, func.count(FigMember.id))
                      .join(Farmer, Farmer.id == FigMember.farmer_id)
                      .filter(FigMember.fig_id.in_(fig_ids or [""]), FigMember.is_active,
                              Farmer.is_active).group_by(FigMember.fig_id).all())
        names = member_names_by_fig(fig_ids, db)
        acts = _activity_ids_by_fig(db, fig_ids)
        out = []
        for f in figs:
            d = f.model_dump()
            d["activity_ids"] = acts.get(f.id, [])
            d["total_members"] = counts.get(f.id, 0)
            d["member_names"] = names.get(f.id, [])
            out.append(d)
        return out

    # Only opt-in via `page` triggers the new paginated {items,total} shape; omitting it
    # preserves the exact legacy flat-array contract relied on by meetings/page.tsx and
    # users/fig-presidents/page.tsx, neither of which ever pass `page`.
    if page is None:
        return _rows_with_members(query.all())
    size = page_size or 20
    if size not in _PAGE_SIZES:
        raise HTTPException(400, "page_size must be one of 10, 20, 50, 100")
    total = query.count()
    rows = query.offset((page - 1) * size).limit(size).all()
    return {"items": _rows_with_members(rows), "total": total}


@router.get("/{fig_id}")
def get_fig(fig_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_session)):
    f = db.query(Fig).filter(Fig.id == fig_id).first()
    if not f:
        raise HTTPException(404, "Not found")
    if user.role == "DISTRICT_ADMIN" and f.district_id != active_district(user):
        raise HTTPException(403, "District scope mismatch")
    if user.role == "FIG_PRESIDENT" and f.id != user.fig_id:
        raise HTTPException(403, "FIG scope mismatch")
    members = (db.query(FigMember).join(Farmer, Farmer.id == FigMember.farmer_id)
               .filter(FigMember.fig_id == fig_id, FigMember.is_active, Farmer.is_active).all())
    farmer_ids = [m.farmer_id for m in members]
    farmers = {fr.id: fr for fr in db.query(Farmer).filter(Farmer.id.in_(farmer_ids or [""])).all()}
    data = f.model_dump()
    data["activity_ids"] = _activity_ids_by_fig(db, [f.id]).get(f.id, [])
    data["total_members"] = len(members)
    data["members"] = [{
        "id": m.id, "fig_id": m.fig_id, "farmer_id": m.farmer_id, "role": m.role,
        "is_active": m.is_active, "farmer": (farmers.get(m.farmer_id).model_dump() if farmers.get(m.farmer_id) else None),
    } for m in members]
    return data


@router.patch("/{fig_id}")
def update_fig(fig_id: str, body: FigUpdateIn,
               user: User = Depends(require_roles("DISTRICT_ADMIN")),
               db: Session = Depends(get_session)):
    fig = db.query(Fig).filter(Fig.id == fig_id).first()
    if not fig:
        raise HTTPException(404, "Not found")
    if fig.district_id != active_district(user):
        raise HTTPException(403, "District scope mismatch")
    data = body.model_dump(exclude_unset=True)
    new_activities = data.pop("activity_ids", None)
    if new_activities is not None:
        current_members = [m.farmer_id for m in db.query(FigMember).filter(
            FigMember.fig_id == fig_id, FigMember.is_active).all()]
        new_activities = _validate_fig_activities(
            db, data.get("silk_type_id", fig.silk_type_id), new_activities, current_members)
    for k, v in data.items():
        setattr(fig, k, v)
    if new_activities is not None:
        _set_fig_activities(db, fig.id, new_activities)
    fig.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(fig)
    return fig


@router.patch("/{fig_id}/active")
def toggle_fig(fig_id: str, body: ActiveToggleIn,
               user: User = Depends(require_roles("DISTRICT_ADMIN")),
               db: Session = Depends(get_session)):
    fig = db.query(Fig).filter(Fig.id == fig_id).first()
    if not fig:
        raise HTTPException(404, "Not found")
    if user.role == "DISTRICT_ADMIN" and fig.district_id != active_district(user):
        raise HTTPException(403, "District scope mismatch")
    fig.is_active = body.is_active
    db.commit()
    return {"ok": True, "is_active": fig.is_active}


def active_member_count(db: Session, fig_id: str) -> int:
    """A FIG's real strength: an active membership row whose farmer is ALSO still active.

    Deactivating a farmer has to make the FIG genuinely smaller, otherwise the
    minimum-strength rule can never fire — the count would stay put while the FIG quietly
    lost a working member. Every place that reports or enforces a member count goes
    through this."""
    return (db.query(func.count(FigMember.id))
            .join(Farmer, Farmer.id == FigMember.farmer_id)
            .filter(FigMember.fig_id == fig_id, FigMember.is_active, Farmer.is_active)
            .scalar() or 0)


def min_fig_members(db: Session) -> int:
    settings = db.query(FigSettings).first()
    return settings.min_members if settings else 1


def _president_farmer_id(db: Session, fig_id: str) -> Optional[str]:
    row = db.query(FigMember.farmer_id).filter(
        FigMember.fig_id == fig_id, FigMember.role == "President", FigMember.is_active).first()
    return row[0] if row else None


@router.post("/members")
def add_member(body: FigMemberIn, user: User = Depends(require_roles("DISTRICT_ADMIN")),
               db: Session = Depends(get_session)):
    fig = db.query(Fig).filter(Fig.id == body.fig_id).first()
    if not fig:
        raise HTTPException(404, "FIG not found")
    if user.role == "DISTRICT_ADMIN" and fig.district_id != active_district(user):
        raise HTTPException(403, "District scope mismatch")
    if db.query(FigMember).filter(FigMember.farmer_id == body.farmer_id, FigMember.is_active).first():
        raise HTTPException(400, "Farmer already in an active FIG")
    db.add(FigMember(fig_id=body.fig_id, farmer_id=body.farmer_id, role=body.role))
    db.commit()
    return {"ok": True}


@router.delete("/members/{member_id}")
def remove_member(member_id: str, user: User = Depends(require_roles("DISTRICT_ADMIN")),
                  db: Session = Depends(get_session)):
    m = db.query(FigMember).filter(FigMember.id == member_id).first()
    if not m:
        raise HTTPException(404, "Not found")
    fig = db.query(Fig).filter(Fig.id == m.fig_id).first()
    # This check did not exist at all before: any District Admin could remove a member from
    # any FIG in any district. Unreachable while there was no UI; live the moment there is one.
    if not fig or fig.district_id != active_district(user):
        raise HTTPException(403, "District scope mismatch")
    if m.role == "President":
        raise HTTPException(
            400, "This member is the FIG President. Assign the presidency to another member "
                 "first, then remove them.")
    minimum = min_fig_members(db)
    if active_member_count(db, m.fig_id) <= minimum:
        raise HTTPException(
            400, f"{fig.fig_name} is already at the minimum of {minimum} member(s). "
                 f"Add a replacement member first, then remove this one.")
    m.is_active = False
    m.exit_date = datetime.now(timezone.utc)
    db.commit()
    return {"ok": True}


@router.post("/president")
def set_president(body: PresidentSetIn, user: User = Depends(require_roles("DISTRICT_ADMIN")),
                  db: Session = Depends(get_session)):
    fig = db.query(Fig).filter(Fig.id == body.fig_id).first()
    if not fig:
        raise HTTPException(404, "FIG not found")
    if user.role == "DISTRICT_ADMIN" and fig.district_id != active_district(user):
        raise HTTPException(403, "District scope mismatch")
    # Demote existing presidents — both the FigMember role flag and, since a FIG President's
    # login is just their own farmer account promoted in place (not a separate account), the
    # linked User row too, so an outgoing president loses elevated access but keeps their own
    # login (mobile/password untouched).
    for m in db.query(FigMember).filter(FigMember.fig_id == body.fig_id, FigMember.role == "President", FigMember.is_active).all():
        m.role = "Member"
        outgoing_login = db.query(User).filter(
            User.role == "FIG_PRESIDENT", User.fig_id == body.fig_id, User.farmer_id == m.farmer_id).first()
        if outgoing_login:
            outgoing_login.role = "FARMER"
            outgoing_login.fig_id = None
    # Promote selected member
    member = db.query(FigMember).filter(FigMember.fig_id == body.fig_id, FigMember.farmer_id == body.farmer_id, FigMember.is_active).first()
    if not member:
        raise HTTPException(400, "Farmer is not an active member of this FIG")
    member.role = "President"
    # Promote the farmer's own existing login in place — never a separate account/password.
    farmer = db.query(Farmer).filter(Farmer.id == body.farmer_id).first()
    president_name = f"{farmer.first_name} {farmer.last_name}".strip() if farmer else None
    login = db.query(User).filter(User.farmer_id == body.farmer_id).first()
    if login:
        login.role = "FIG_PRESIDENT"
        login.fig_id = body.fig_id
        login.district_id = fig.district_id
        login.name = president_name
    else:
        # Defensive fallback only — every farmer should already have a login (auto-provisioned
        # at registration, or via the one-off backfill script), but don't hard-fail if one
        # somehow doesn't exist yet.
        db.add(User(mobile_no=farmer.mobile_no, password_hash=hash_password(DEFAULT_FARMER_PASSWORD),
                    role="FIG_PRESIDENT", farmer_id=body.farmer_id, fig_id=body.fig_id,
                    district_id=fig.district_id, name=president_name))
    db.commit()
    return {"ok": True}

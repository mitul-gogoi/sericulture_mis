"""Who owes a monthly submission — the one place that decides it.

Before this, the same question was answered three different ways and only one of them was
right. `meeting_reports.submission_status_rows` gated on formation date; `reports._submission_stats`
computed `total_figs * len(months)` with no gate at all; the State and District dashboards counted
every active FIG. So a newly-formed FIG was already being counted as pending on the dashboard while
being correctly absent from the grid.

Adding dormancy on top of three disagreeing denominators would have made it worse, not better: a
grid reading "1 pending, 3 dormant" beside a tile still reading "4 pending" teaches people to
distrust both numbers. So every consumer now reads the functions here.

Two distinct reasons not to expect a submission, kept distinct on purpose:

  * Not yet formed -- the FIG did not exist that month, so it produces no row at all.
  * Paused -- it exists and is declared dormant, so it produces a row saying so. That is
    information the Directorate wants, and keeping the row is what lets a District Admin spot
    someone dormant suspiciously long.
"""
from typing import Optional

from sqlalchemy.orm import Session

from app.models import Fig, SubmissionPause, _now

# Coded rather than free text so the Directorate can report on *why* capacity is idle.
REASON_CODES = ("OFF_SEASON", "NO_CROP_PLANNED", "AWAITING_INPUTS", "MEMBERS_UNAVAILABLE", "OTHER")
REASON_LABELS = {
    "OFF_SEASON": "Off season",
    "NO_CROP_PLANNED": "No crop planned",
    "AWAITING_INPUTS": "Awaiting inputs",
    "MEMBERS_UNAVAILABLE": "Members unavailable",
    "OTHER": "Other",
}
# A pause must be consciously renewed rather than drifting into permanence.
MAX_PAUSE_MONTHS = 12


def _active_pause_q(db: Session, owner_type: str, owner_id: str):
    return db.query(SubmissionPause).filter(
        SubmissionPause.owner_type == owner_type,
        SubmissionPause.owner_id == owner_id,
        SubmissionPause.cancelled_at.is_(None))


def active_pause(db: Session, owner_type: str, owner_id: str,
                 month: str) -> Optional[SubmissionPause]:
    """The uncancelled pause covering `month`, if any.

    Month keys are YYYY-MM strings throughout this system, so lexicographic comparison is both
    correct and the existing idiom (see meeting_reports' formation-date gate). Both ends are
    inclusive."""
    return _active_pause_q(db, owner_type, owner_id).filter(
        SubmissionPause.from_month <= month,
        SubmissionPause.to_month >= month).first()


def paused_owner_ids(db: Session, owner_type: str, month: str,
                     district_id: Optional[str] = None) -> set[str]:
    """Every owner of this kind paused for `month` — one query instead of one per owner."""
    q = db.query(SubmissionPause.owner_id).filter(
        SubmissionPause.owner_type == owner_type,
        SubmissionPause.cancelled_at.is_(None),
        SubmissionPause.from_month <= month,
        SubmissionPause.to_month >= month)
    if district_id:
        q = q.filter(SubmissionPause.district_id == district_id)
    return {r[0] for r in q.all()}


def expected_fig_ids(db: Session, month: str,
                     district_id: Optional[str] = None) -> set[str]:
    """FIGs that owe a submission for `month`: active, formed before it, and not paused.

    This is the denominator. Every "X of Y submitted", every Pending count and the district
    heatmap all derive from it, which is what makes those four numbers agree."""
    q = db.query(Fig.id, Fig.formation_date).filter(Fig.is_active)
    if district_id:
        q = q.filter(Fig.district_id == district_id)
    formed = {fid for fid, formation_date in q.all()
              if formation_date and formation_date.strftime("%Y-%m") < month}
    return formed - paused_owner_ids(db, "FIG", month, district_id)


def is_farmer_expected(db: Session, farmer_id: str, month: str) -> bool:
    return active_pause(db, "FARMER", farmer_id, month) is None


def overlapping_pause(db: Session, owner_type: str, owner_id: str,
                      from_month: str, to_month: str,
                      exclude_id: Optional[str] = None) -> Optional[SubmissionPause]:
    """Two overlapping pauses for one owner would make "is this month paused" ambiguous."""
    q = _active_pause_q(db, owner_type, owner_id).filter(
        SubmissionPause.from_month <= to_month,
        SubmissionPause.to_month >= from_month)
    if exclude_id:
        q = q.filter(SubmissionPause.id != exclude_id)
    return q.first()


def months_between(from_month: str, to_month: str) -> int:
    """Inclusive count of YYYY-MM months, used only for the maximum-span check."""
    fy, fm = int(from_month[:4]), int(from_month[5:7])
    ty, tm = int(to_month[:4]), int(to_month[5:7])
    return (ty - fy) * 12 + (tm - fm) + 1


def cancel_pause_for_activity(db: Session, owner_type: str, owner_id: str, month: str,
                              reason: str, cancelled_by_user_id: Optional[str] = None) -> bool:
    """End a pause because the owner has demonstrably done something.

    Submitting, or opening a crop, is itself evidence of activity — so it cancels the pause
    rather than being rejected by it. Rejecting would be the wrong lesson entirely: the whole
    point of this feature is to reduce friction, not add a new way to be blocked.

    Does not commit; the caller's transaction owns that."""
    pause = active_pause(db, owner_type, owner_id, month)
    if not pause:
        return False
    pause.cancelled_at = _now()
    pause.cancelled_by_user_id = cancelled_by_user_id
    pause.cancel_reason = reason
    return True

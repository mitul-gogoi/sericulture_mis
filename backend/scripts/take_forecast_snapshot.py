"""Record what every open crop is currently expected to yield.

Run this weekly. It is the only way the system ever accumulates forecast-accuracy history:
once a crop is harvested, what anyone believed about it eight weeks earlier is unrecoverable
unless it was written down at the time. After a few seasons this is what lets an FPC say "our
eight-week forecast has landed within 6% for the last five crops" — the difference between a
projection and something a purchase commitment can rest on.

    python scripts/take_forecast_snapshot.py

Idempotent: one row per lot per day, so re-running it the same day changes nothing. Read-only
with respect to every other table, so unlike the other scripts here it is safe against any
database — no --confirm gate and no local-only guard.
"""
import os
import sys
from datetime import date, datetime, timezone

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.core.db import SessionLocal            # noqa: E402
from app.models import CropLot, ForecastSnapshot  # noqa: E402
from app.services.crop_lots import OPEN_STATUSES  # noqa: E402


def main() -> int:
    today = datetime.now(timezone.utc).date()
    db = SessionLocal()
    try:
        existing = {
            lot_id for (lot_id,) in
            db.query(ForecastSnapshot.crop_lot_id).filter(
                ForecastSnapshot.taken_on == today).all()
        }
        lots = db.query(CropLot).filter(CropLot.status.in_(OPEN_STATUSES)).all()
        written = 0
        for lot in lots:
            if lot.id in existing:
                continue
            db.add(ForecastSnapshot(
                taken_on=today, crop_lot_id=lot.id,
                expected_harvest_date=lot.expected_harvest_date,
                expected_output_qty=lot.expected_output_qty,
                input_qty=lot.input_qty, status=lot.status))
            written += 1
        db.commit()
        print(f"{today}: {len(lots)} open crop(s), {written} snapshot(s) written, "
              f"{len(lots) - written} already recorded today")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())

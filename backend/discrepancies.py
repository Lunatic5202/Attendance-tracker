"""Office-day reconciliation: provisional credit, never a fabricated departure.

The rule is derived from the preserved attendance record and the current office
date. It works after downtime and without a scheduler or mutation of raw scans.
A real checkout or audited HR correction replaces provisional credit with actual
hours. Setting the minimum to zero restores the previous overnight scan policy.
"""
import math
import os

from backend import database as db


def minimum_hours() -> float:
    try:
        value = float(os.getenv("MISSING_CHECKOUT_MIN_HOURS", "8"))
        if math.isfinite(value) and 0 <= value <= 24:
            return value
    except ValueError:
        pass
    return 8.0


def is_missing_checkout(row: dict, today: str, minimum: float) -> bool:
    return bool(minimum > 0 and row.get("date") and row["date"] < today
                and row.get("check_in") and not row.get("check_out"))


def decorate(row: dict, today: str | None = None, minimum: float | None = None) -> dict:
    """Decorate a decrypted office attendance row; leave actual hours intact."""
    today = today or db.today_str()
    minimum = minimum_hours() if minimum is None else minimum
    verified = float(row.get("hours") or 0)
    missing = is_missing_checkout(row, today, minimum)
    provisional = round(max(0.0, minimum - verified), 3) if missing else 0.0
    row.update(
        missing_checkout=missing,
        verified_hours=verified,
        provisional_hours=provisional,
        credited_hours=round(verified + provisional, 3),
        credit_basis="minimum-missing-checkout" if missing else "completed-sessions",
        credit_minimum_hours=minimum if missing else None,
    )
    return row

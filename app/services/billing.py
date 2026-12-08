"""Which fees fall due in which month. Pure rules, no database.

One invoice per student per month. Months are numbered from the start of the academic year:
monthly fees fall due every month, quarterly ones in months 1, 4, 7 and 10, annual ones in
month 1. Term fees need the school's term dates and one-time fees a per-student charge;
neither is billed by a bulk run.
"""

import re
from datetime import UTC, date, datetime, timedelta, timezone

from app.core.errors import AppError
from app.models.fees import Frequency

# India has one time zone and no daylight saving.
INDIA = timezone(timedelta(hours=5, minutes=30))
_PERIOD = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")
_DUE_MONTHS: dict[Frequency, frozenset[int]] = {
    Frequency.MONTHLY: frozenset(range(1, 13)),
    Frequency.QUARTERLY: frozenset({1, 4, 7, 10}),
    Frequency.ANNUAL: frozenset({1}),
}


def _invalid_period() -> AppError:
    return AppError(
        "INVALID_PERIOD", "Choose a month inside the academic year, such as 2026-04.", 422
    )


def month_of_year(period_key: str, starts_on: date, ends_on: date) -> int:
    """1 for the first month of the academic year."""
    match = _PERIOD.match(period_key)
    if not match:
        raise _invalid_period()
    year, month = int(match[1]), int(match[2])
    if not (starts_on.year, starts_on.month) <= (year, month) <= (ends_on.year, ends_on.month):
        raise _invalid_period()
    return (year - starts_on.year) * 12 + month - starts_on.month + 1


def is_due(frequency: Frequency, month: int) -> bool:
    # A year longer than twelve months starts the cycle again.
    return (month - 1) % 12 + 1 in _DUE_MONTHS.get(frequency, frozenset())


def due_date(period_key: str, due_day: int) -> date:
    return date.fromisoformat(f"{period_key}-{due_day:02d}")


def today_in_india(now: datetime | None = None) -> date:
    return (now or datetime.now(UTC)).astimezone(INDIA).date()

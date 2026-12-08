from datetime import date, datetime, timedelta, timezone

import pytest

from app.core.errors import AppError
from app.models.fees import Frequency
from app.services import billing

APRIL = date(2026, 4, 1)
MARCH = date(2027, 3, 31)


@pytest.mark.parametrize(
    ("period", "month"), [("2026-04", 1), ("2026-07", 4), ("2026-12", 9), ("2027-03", 12)]
)
def test_a_period_is_numbered_within_its_academic_year(period: str, month: int) -> None:
    assert billing.month_of_year(period, APRIL, MARCH) == month


@pytest.mark.parametrize("period", ["2026-03", "2027-04", "2026-13", "2026-Q1", "T1", "", "26-04"])
def test_periods_outside_the_year_or_badly_written_are_refused(period: str) -> None:
    with pytest.raises(AppError) as error:
        billing.month_of_year(period, APRIL, MARCH)

    assert (error.value.code, error.value.status_code) == ("INVALID_PERIOD", 422)


@pytest.mark.parametrize(
    ("frequency", "months"),
    [
        (Frequency.MONTHLY, list(range(1, 13))),
        (Frequency.QUARTERLY, [1, 4, 7, 10]),
        (Frequency.ANNUAL, [1]),
        # Needs the school's term dates, and a per-student charge, respectively.
        (Frequency.TERM, []),
        (Frequency.ONE_TIME, []),
    ],
)
def test_each_frequency_falls_due_in_its_own_months(
    frequency: Frequency, months: list[int]
) -> None:
    assert [m for m in range(1, 13) if billing.is_due(frequency, m)] == months


def test_the_due_date_is_the_due_day_of_the_billed_month() -> None:
    assert billing.due_date("2027-02", 28) == date(2027, 2, 28)


def test_today_is_the_indian_date_even_late_in_the_evening_utc() -> None:
    late_utc = datetime(2026, 12, 8, 19, 0, tzinfo=timezone(timedelta(0)))

    assert billing.today_in_india(late_utc) == date(2026, 12, 9)

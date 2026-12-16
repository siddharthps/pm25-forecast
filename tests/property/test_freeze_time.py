"""The freeze's clock rule (D-014, D-112): any instant agrees with a simple reference.

The gate opens when the date in America/Chicago is on or after the freeze day. The reference
works the Chicago date out by hand from the US daylight-saving rule (from 2007: 02:00 local on
the second Sunday of March to 02:00 local on the first Sunday of November, UTC-5 inside, UTC-6
outside), so a zone dropped or a fixed offset used in the code would disagree with it, in winter
or in summer.
"""

from datetime import UTC, date, datetime, timedelta

from hypothesis import given
from hypothesis import strategies as st

from airwatch.training.final_test import FREEZE_DAY, freeze_open

SUNDAY = 6


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(SUNDAY - first.weekday()) % 7 + 7 * (n - 1))


def chicago_date(instant: datetime) -> date:
    year = instant.year
    dst_starts = datetime.combine(_nth_sunday(year, 3, 2), datetime.min.time(), UTC) + timedelta(
        hours=8
    )
    dst_ends = datetime.combine(_nth_sunday(year, 11, 1), datetime.min.time(), UTC) + timedelta(
        hours=7
    )
    offset = 5 if dst_starts <= instant < dst_ends else 6
    return (instant - timedelta(hours=offset)).date()


INSTANTS = st.datetimes(
    min_value=datetime(2026, 1, 2),  # noqa: DTZ001  (Hypothesis takes naive bounds; zone below)
    max_value=datetime(2027, 12, 30),  # noqa: DTZ001
    timezones=st.just(UTC),
)


@given(INSTANTS)
def test_the_gate_agrees_with_the_reference(instant: datetime) -> None:
    assert freeze_open(instant) is (chicago_date(instant) >= FREEZE_DAY)


@given(st.integers(-48 * 60, 48 * 60))
def test_around_the_freeze_to_the_minute(minutes: int) -> None:
    instant = datetime(2026, 12, 23, 6, 0, tzinfo=UTC) + timedelta(minutes=minutes)
    assert freeze_open(instant) is (minutes >= 0)


def test_the_reference_itself_on_known_instants() -> None:
    assert chicago_date(datetime(2026, 12, 23, 5, 59, tzinfo=UTC)) == date(2026, 12, 22)
    assert chicago_date(datetime(2026, 12, 23, 6, 0, tzinfo=UTC)) == date(2026, 12, 23)
    assert chicago_date(datetime(2026, 7, 1, 4, 59, tzinfo=UTC)) == date(2026, 6, 30)
    assert chicago_date(datetime(2026, 7, 1, 5, 0, tzinfo=UTC)) == date(2026, 7, 1)
    assert chicago_date(datetime(2026, 3, 8, 7, 59, tzinfo=UTC)) == date(2026, 3, 8)
    assert chicago_date(datetime(2026, 11, 1, 6, 59, tzinfo=UTC)) == date(2026, 11, 1)

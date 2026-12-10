"""T27's key's "must never" rule (#81 box 3; D-008, D-091), on generated dates.

Without the key, the bootstrap refuses a run of days exactly when at least one row falls in 2025,
and the refusal counts those rows; with the key, it never refuses for that reason. The days are
consecutive, each with one to three monitors, so no resample is empty.
"""

from datetime import date, timedelta

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from airwatch.evaluation.bootstrap import mae_gap_interval
from airwatch.evaluation.guard import TestPeriodError, TestRead

DAY0 = date(2024, 11, 1)
OFFSETS = st.tuples(st.integers(0, 500), st.lists(st.integers(1, 3), min_size=1, max_size=30))


def _rows(offsets: tuple[int, list[int]]) -> tuple[list[date], np.ndarray, np.ndarray]:
    start, monitors = offsets
    dates = [DAY0 + timedelta(days=start + k) for k, m in enumerate(monitors) for _ in range(m)]
    return dates, np.full(len(dates), 2.0), np.ones(len(dates))


@given(OFFSETS)
def test_without_the_key_any_test_year_row_is_refused_and_counted(
    offsets: tuple[int, list[int]],
) -> None:
    dates, baseline, model = _rows(offsets)
    in_test = sum(d.year == 2025 for d in dates)
    if in_test:
        with pytest.raises(TestPeriodError, match=rf"^bootstrap: {in_test} in the test period,"):
            mae_gap_interval(dates, baseline, model, resamples=5)
    else:
        assert mae_gap_interval(dates, baseline, model, resamples=5).gap == 1.0


@given(OFFSETS)
def test_with_the_key_no_row_is_refused(offsets: tuple[int, list[int]]) -> None:
    dates, baseline, model = _rows(offsets)
    assert mae_gap_interval(dates, baseline, model, resamples=5, key=TestRead()).gap == 1.0

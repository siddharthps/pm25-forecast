"""The block bootstrap's "must never" rules (#81, D-045), on generated data.

Identical forecasters give no gap; the same seed gives the same interval; the order of the rows
(monitors within a day, or days) never changes the result; swapping the two forecasters negates
the gap and mirrors the interval, swapping `better` and `worse`; and every resample is made of
seven-day calendar blocks that wrap around the window.
"""

from datetime import date, timedelta
from random import Random

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from airwatch.evaluation.bootstrap import BLOCK_DAYS, block_days, mae_gap_interval, verdict

DAY0 = date(2026, 1, 5)
RESAMPLES = 60
ERRORS = st.floats(-50.0, 50.0, allow_nan=False)
ROWS = st.lists(st.tuples(st.integers(0, 30), ERRORS, ERRORS), min_size=1, max_size=40)
FLIPPED = {"better": "worse", "worse": "better", "no clear difference": "no clear difference"}


def _columns(rows: list[tuple[int, float, float]]) -> tuple[list[date], np.ndarray, np.ndarray]:
    dates = [DAY0 + timedelta(days=k) for k, _, _ in rows]
    return dates, np.array([b for _, b, _ in rows]), np.array([m for _, _, m in rows])


def _dense(rows: list[tuple[int, float, float]]) -> list[tuple[int, float, float]]:
    present = {k for k, _, _ in rows}
    return rows + [(k, 1.0, 1.0) for k in range(max(present) + 1) if k not in present]


@given(ROWS, st.integers(0, 2**32 - 1))
def test_identical_forecasters_give_no_gap(rows: list[tuple[int, float, float]], seed: int) -> None:
    dates, baseline, _ = _columns(_dense(rows))
    result = mae_gap_interval(dates, baseline, baseline.copy(), resamples=RESAMPLES, seed=seed)
    assert (result.gap, result.low, result.high) == (0.0, 0.0, 0.0)
    assert result.verdict == "no clear difference"


@given(ROWS, st.integers(0, 2**32 - 1))
def test_the_same_seed_gives_the_same_interval(
    rows: list[tuple[int, float, float]], seed: int
) -> None:
    dates, baseline, model = _columns(_dense(rows))
    first = mae_gap_interval(dates, baseline, model, resamples=RESAMPLES, seed=seed)
    again = mae_gap_interval(
        list(dates), baseline.copy(), model.copy(), resamples=RESAMPLES, seed=seed
    )
    assert first == again


@given(ROWS, st.randoms(use_true_random=False))
def test_the_order_of_the_rows_never_changes_the_result(
    rows: list[tuple[int, float, float]], shuffler: Random
) -> None:
    rows = _dense(rows)
    shuffled = list(rows)
    shuffler.shuffle(shuffled)
    first = mae_gap_interval(*_columns(rows), resamples=RESAMPLES, seed=1)
    again = mae_gap_interval(*_columns(shuffled), resamples=RESAMPLES, seed=1)
    assert again.gap == pytest.approx(first.gap, rel=1e-9, abs=1e-12)
    assert again.low == pytest.approx(first.low, rel=1e-9, abs=1e-12)
    assert again.high == pytest.approx(first.high, rel=1e-9, abs=1e-12)


@given(ROWS, st.integers(0, 2**32 - 1))
def test_swapping_the_forecasters_mirrors_the_result(
    rows: list[tuple[int, float, float]], seed: int
) -> None:
    dates, baseline, model = _columns(_dense(rows))
    forward = mae_gap_interval(dates, baseline, model, resamples=RESAMPLES, seed=seed)
    back = mae_gap_interval(dates, model, baseline, resamples=RESAMPLES, seed=seed)
    assert back.gap == pytest.approx(-forward.gap, rel=1e-9, abs=1e-12)
    assert back.low == pytest.approx(-forward.high, rel=1e-9, abs=1e-12)
    assert back.high == pytest.approx(-forward.low, rel=1e-9, abs=1e-12)
    if abs(forward.low) > 1e-9 and abs(forward.high) > 1e-9:
        assert back.verdict == FLIPPED[forward.verdict]


@given(st.floats(-10.0, 10.0), st.floats(0.0, 10.0))
def test_the_verdict_reads_only_the_interval_against_zero(low: float, width: float) -> None:
    high = low + width
    expected = "better" if low > 0 else "worse" if high < 0 else "no clear difference"
    assert verdict(low, high) == expected


@given(st.integers(1, 60), st.integers(1, 20), st.integers(0, 2**32 - 1))
def test_every_resample_is_seven_day_calendar_blocks_wrapping_round(
    n_days: int, resamples: int, seed: int
) -> None:
    drawn = block_days(n_days, resamples, seed)
    assert drawn.shape == (resamples, n_days)
    for row in drawn:
        for start in range(0, n_days, BLOCK_DAYS):
            block = row[start : start + BLOCK_DAYS]
            expected = (block[0] + np.arange(len(block))) % n_days
            assert list(block) == list(expected)


def test_every_day_can_start_a_block() -> None:
    drawn = block_days(30, 1_000, 5)
    starts = drawn[:, ::BLOCK_DAYS]
    assert set(starts.ravel().tolist()) == set(range(30))

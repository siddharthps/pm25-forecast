"""The block bootstrap's interval and verdict (#81, D-045), on simulated data only.

Known answers first: a window of seven days or fewer resamples every day exactly once, so its
interval is the hand-computed gap; a slow row-by-row reference reproduces the module on a calendar
with a missing day; and on simulated years with a planted gap the interval covers it at about the
stated rate.
"""

from datetime import date, timedelta

import numpy as np
import pytest

from airwatch.errors import ReportableError
from airwatch.evaluation.bootstrap import (
    BLOCK_DAYS,
    LEVEL,
    RESAMPLES,
    SEED,
    block_days,
    mae_gap_interval,
    verdict,
)

DAY0 = date(2026, 1, 5)


def _days(offsets: list[int]) -> list[date]:
    return [DAY0 + timedelta(days=k) for k in offsets]


def test_the_parameters_are_d045s() -> None:
    assert (BLOCK_DAYS, RESAMPLES, LEVEL) == (7, 10_000, 0.95)
    assert SEED == 20261205


@pytest.mark.parametrize(
    ("low", "high", "expected"),
    [
        (1e-12, 2.0, "better"),
        (0.0, 2.0, "no clear difference"),
        (-1.0, 1.0, "no clear difference"),
        (-2.0, 0.0, "no clear difference"),
        (-2.0, -1e-12, "worse"),
        (0.0, 0.0, "no clear difference"),
    ],
)
def test_the_verdict_at_its_edges(low: float, high: float, expected: str) -> None:
    assert verdict(low, high) == expected


def test_verdict_refuses_an_interval_upside_down() -> None:
    with pytest.raises(ReportableError, match=r"^the interval's low end is above its high end$"):
        verdict(2.0, 1.0)


def test_a_short_window_resamples_every_day_once_so_the_interval_is_the_gap() -> None:
    dates = _days([0, 0, 1, 2, 2])
    baseline = np.array([3.0, -1.0, 4.0, 2.0, -6.0])
    model = np.array([1.0, 1.5, -0.5, 2.5, 3.0])
    result = mae_gap_interval(dates, baseline, model, resamples=200, seed=7)
    expected_gap = 16.0 / 5 - 8.5 / 5
    assert result.gap == pytest.approx(expected_gap, rel=1e-12)
    assert result.low == pytest.approx(expected_gap, rel=1e-12)
    assert result.high == pytest.approx(expected_gap, rel=1e-12)
    assert result.verdict == "better"


def test_the_gap_is_baseline_mae_minus_model_mae() -> None:
    dates = _days([0, 1])
    result = mae_gap_interval(dates, np.array([1.0, 1.0]), np.array([2.0, -4.0]), resamples=10)
    assert result.gap == pytest.approx(1.0 - 3.0)
    assert result.verdict == "worse"


def _reference(
    dates: list[date], baseline: np.ndarray, model: np.ndarray, resamples: int, seed: int
) -> tuple[float, float]:
    first = min(dates)
    n_days = (max(dates) - first).days + 1
    gaps = []
    for row in block_days(n_days, resamples, seed):
        total_b = total_m = 0.0
        count = 0
        for day in row:
            for d, b, m in zip(dates, baseline, model, strict=True):
                if (d - first).days == day:
                    total_b += abs(b)
                    total_m += abs(m)
                    count += 1
        gaps.append((total_b - total_m) / count)
    low, high = np.quantile(gaps, [0.025, 0.975])
    return float(low), float(high)


def test_a_slow_reference_on_calendar_days_with_one_missing_reproduces_the_interval() -> None:
    rng = np.random.default_rng(3)
    offsets = [k for k in range(20) if k != 9 for _ in range(1 + k % 3)]
    dates = _days(offsets)
    baseline = rng.normal(0.0, 3.0, len(dates))
    model = rng.normal(0.5, 2.0, len(dates))
    result = mae_gap_interval(dates, baseline, model, resamples=40, seed=11)
    low, high = _reference(dates, baseline, model, resamples=40, seed=11)
    assert result.low == pytest.approx(low, rel=1e-9)
    assert result.high == pytest.approx(high, rel=1e-9)
    assert result.low < result.high


def test_the_interval_covers_a_planted_gap_at_about_the_stated_rate() -> None:
    rng = np.random.default_rng(20261205)
    planted, n_days, monitors, years = 0.3, 365, 5, 200
    dates = _days([k for k in range(n_days) for _ in range(monitors)])
    covered = 0
    for _ in range(years):
        drift = np.zeros(n_days)
        shocks = rng.normal(0.0, 0.6, n_days)
        for k in range(1, n_days):
            drift[k] = 0.6 * drift[k - 1] + shocks[k]
        baseline = 6.0 + rng.normal(0.0, 1.0, n_days * monitors)
        model = baseline - planted - np.repeat(drift, monitors) + rng.normal(0.0, 0.3, len(dates))
        result = mae_gap_interval(
            dates, baseline, model, resamples=1_000, seed=int(rng.integers(10**9))
        )
        covered += result.low <= planted <= result.high
    assert 0.88 <= covered / years <= 0.99


@pytest.mark.parametrize(
    ("dates", "baseline", "model", "message"),
    [
        ([], [], [], r"^no rows to compare$"),
        (_days([0, 1]), [1.0, 2.0], [1.0], r"^2 dates, 2 baseline errors, 1 model errors$"),
        (_days([0, 1]), [1.0, np.nan], [1.0, 2.0], r"^1 blank errors$"),
        (_days([0, 1]), [1.0, 2.0], [np.inf, 2.0], r"^1 blank errors$"),
    ],
)
def test_bad_input_is_refused_with_why(
    dates: list[date], baseline: list[float], model: list[float], message: str
) -> None:
    with pytest.raises(ReportableError, match=message):
        mae_gap_interval(dates, np.array(baseline), np.array(model), resamples=10)


def test_a_resample_that_draws_no_rows_is_refused() -> None:
    dates = _days([0, 100])
    with pytest.raises(ReportableError, match=r"^\d+ of 50 resamples drew no rows$"):
        mae_gap_interval(dates, np.array([1.0, 2.0]), np.array([1.0, 1.0]), resamples=50)


def test_the_seed_pins_the_draws_so_a_published_interval_can_be_rebuilt() -> None:
    assert block_days(10, 3, SEED).tolist() == [
        [9, 0, 1, 2, 3, 4, 5, 3, 4, 5],
        [8, 9, 0, 1, 2, 3, 4, 3, 4, 5],
        [4, 5, 6, 7, 8, 9, 0, 4, 5, 6],
    ]


@pytest.mark.parametrize("missing", ["baseline", "model"])
def test_a_missing_forecast_given_as_none_is_a_blank_error(missing: str) -> None:
    errors = np.array([1.0, None], dtype=object)
    full = np.array([1.0, 2.0])
    baseline, model = (errors, full) if missing == "baseline" else (full, errors)
    with pytest.raises(ReportableError, match=r"^1 blank errors$"):
        mae_gap_interval(_days([0, 1]), baseline, model, resamples=10)

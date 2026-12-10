"""The MAE gap's 95% interval from a circular block bootstrap, and its verdict (#81, D-045).

The gap is the baseline's MAE minus the model's, pooled over every monitor-day, so a positive gap
means the model is better. Days are calendar days from the first date to the last, set on a
circle; each resample draws blocks of seven consecutive days from it, keeping every monitor on a
drawn day together, until the window's length is filled. A day without rows adds none. The
interval is the resamples' percentile interval, and the verdict reads only that interval against
zero. Reported only: nothing here chooses a model. A row dated in the 2025 test year needs T27's
key (D-008, D-091), so only the single test read can bootstrap on it.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal

import numpy as np
from numpy.typing import ArrayLike, NDArray

from airwatch.errors import ReportableError
from airwatch.evaluation.guard import TestRead, require_key
from airwatch.observations.metadata import TEST_YEAR

__all__ = [
    "BLOCK_DAYS",
    "LEVEL",
    "RESAMPLES",
    "SEED",
    "GapInterval",
    "Verdict",
    "block_days",
    "mae_gap_interval",
    "verdict",
]

BLOCK_DAYS = 7
RESAMPLES = 10_000
LEVEL = 0.95
SEED = 20261205
TAILS = (round((1 - LEVEL) / 2, 12), round((1 + LEVEL) / 2, 12))

Verdict = Literal["better", "no clear difference", "worse"]


@dataclass(frozen=True)
class GapInterval:
    """The pooled MAE gap (baseline minus model), its interval and the verdict."""

    gap: float
    low: float
    high: float
    verdict: Verdict


def verdict(low: float, high: float) -> Verdict:
    """`better` if the whole interval is above zero, `worse` if wholly below; otherwise neither."""
    if low > high:
        raise ReportableError("the interval's low end is above its high end")
    if low > 0:
        return "better"
    if high < 0:
        return "worse"
    return "no clear difference"


def block_days(n_days: int, resamples: int, seed: int) -> NDArray[np.int64]:
    """Day indices for each resample: seven-day blocks on a circle of `n_days`, cut to `n_days`."""
    blocks = math.ceil(n_days / BLOCK_DAYS)
    starts = np.random.default_rng(seed).integers(0, n_days, size=(resamples, blocks))
    days = (starts[:, :, np.newaxis] + np.arange(BLOCK_DAYS)) % n_days
    return days.reshape(resamples, blocks * BLOCK_DAYS)[:, :n_days].astype(np.int64)


def mae_gap_interval(  # noqa: PLR0913  (the rows, the D-045 parameters, and T27's key)
    dates: Sequence[date],
    baseline_error: ArrayLike,
    model_error: ArrayLike,
    *,
    resamples: int = RESAMPLES,
    seed: int = SEED,
    key: TestRead | None = None,
) -> GapInterval:
    """The gap, its percentile interval over `resamples` block resamples, and the verdict."""
    days = np.asarray(dates, dtype="datetime64[D]")
    in_test = days.astype("datetime64[Y]") == np.datetime64(str(TEST_YEAR), "Y")
    require_key("bootstrap", int(in_test.sum()), key)
    baseline = np.asarray(baseline_error, dtype=np.float64)
    model = np.asarray(model_error, dtype=np.float64)
    if not len(days) == len(baseline) == len(model):
        raise ReportableError(
            f"{len(days)} dates, {len(baseline)} baseline errors, {len(model)} model errors"
        )
    if len(days) == 0:
        raise ReportableError("no rows to compare")
    blank = int((~np.isfinite(baseline) | ~np.isfinite(model)).sum())
    if blank:
        raise ReportableError(f"{blank} blank errors")

    offset = (days - days.min()).astype(np.int64)
    n_days = int(offset.max()) + 1
    diff = np.bincount(offset, weights=np.abs(baseline) - np.abs(model), minlength=n_days)
    rows = np.bincount(offset, minlength=n_days)

    drawn = block_days(n_days, resamples, seed)
    drawn_rows = rows[drawn].sum(axis=1)
    empty = int((drawn_rows == 0).sum())
    if empty:
        raise ReportableError(f"{empty} of {resamples} resamples drew no rows")
    gaps = diff[drawn].sum(axis=1) / drawn_rows
    low, high = (float(q) for q in np.quantile(gaps, TAILS))
    return GapInterval(
        gap=float(diff.sum() / rows.sum()), low=low, high=high, verdict=verdict(low, high)
    )

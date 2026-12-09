"""The drift rule agrees with Evidently's own report (#232, T24; D-086).

- Evidently's normed Wasserstein distance reproduces scipy's on a fixed case, the known-number
  check before any threshold built on it is trusted.
- The report uses the frozen methods and each column's own threshold, and the columns it calls
  drifted are exactly the rule's: the published report and the flag can't disagree.
- A dry month (a column with no spread) adds no warning and changes no distance (#239).
"""

import contextlib
import importlib
import math
import warnings
from collections.abc import Callable

import numpy as np
import pandas as pd
import pytest

from airwatch.monitoring import drift

pytestmark = pytest.mark.evidently

SITES = tuple(f"04013{i:04d}" for i in range(10))


def _table(rng: np.random.Generator, n_days: int, shift: float = 0.0) -> pd.DataFrame:
    rows = []
    for _day in range(n_days):
        for site in SITES:
            row: dict[str, object] = {c: rng.normal(10.0, 2.0) for c in drift.DRIFT_NUMERIC}
            row["monitor"] = site
            rows.append(row)
    table = pd.DataFrame(rows)
    table["temp_mean"] += shift
    return table


@pytest.fixture
def wasserstein_distance() -> Callable[[pd.Series, pd.Series], float]:
    """scipy's, the reference implementation, loaded when this test runs (about 1 s to import),
    not when every core-suite worker collects this file."""
    stats = importlib.import_module("scipy.stats")
    distance: Callable[[pd.Series, pd.Series], float] = stats.wasserstein_distance
    return distance


def test_evidentlys_distance_reproduces_scipys(
    wasserstein_distance: Callable[[pd.Series, pd.Series], float],
) -> None:
    rng = np.random.default_rng(232)
    reference, current = _table(rng, 200), _table(rng, 28, shift=1.5)
    distances = drift.column_distances(reference, current)
    for column in ("temp_mean", "pm_mean_d1", "shortwave_mean"):
        expected = wasserstein_distance(reference[column], current[column]) / np.std(
            reference[column]
        )
        assert distances[column] == pytest.approx(expected, rel=1e-12)


def test_the_report_and_the_rule_count_the_same_drifted_columns_ties_included() -> None:
    """Evidently's own count of drifted columns equals the rule's, with one column set exactly
    on its threshold (a tie drifts) and one just above its distance (it doesn't)."""
    rng = np.random.default_rng(86)
    reference, current = _table(rng, 200), _table(rng, 28, shift=1.5)
    distances = drift.column_distances(reference, current)
    thresholds = dict.fromkeys(drift.DRIFT_COLUMNS, 10.0)
    thresholds["temp_mean"] = 0.3
    thresholds["pm_mean_d1"] = distances["pm_mean_d1"]
    thresholds["rh_mean"] = float(np.nextafter(distances["rh_mean"], np.inf))
    snapshot = drift.report(reference, current, thresholds)
    rule = drift.drifted(distances, thresholds)
    assert rule == ("pm_mean_d1", "temp_mean")
    assert drift.report_drift_count(snapshot) == len(rule)
    assert drift.report_distances(snapshot) == distances


@pytest.mark.parametrize("monitor_as_number", [False, True], ids=["text", "number"])
def test_the_report_names_the_frozen_methods_and_thresholds(monitor_as_number: bool) -> None:
    """`pm_hours_d1` holds a few whole numbers, as live, and monitor codes may read as numbers:
    without the explicit definition Evidently guesses the first categorical and, with 40 codes,
    drops the second from the report (checked with Evidently 0.7.23)."""
    rng = np.random.default_rng(7)
    thresholds = {c: 0.25 + i / 100 for i, c in enumerate(drift.DRIFT_COLUMNS)}
    reference, current = _table(rng, 60), _table(rng, 28)
    for table in (reference, current):
        table["pm_hours_d1"] = rng.integers(20, 25, size=len(table))
        if monitor_as_number:
            table["monitor"] = 40130000 + rng.integers(0, 40, size=len(table))
    snapshot = drift.report(reference, current, thresholds)
    names = [m["metric_name"] for m in snapshot.dict()["metrics"]]
    for column, threshold in thresholds.items():
        method = "jensenshannon" if column == "monitor" else "wasserstein"
        assert f"ValueDrift(column={column},method={method},threshold={threshold})" in names


def _dry_month() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Phoenix's dry season: no rain on any of the window's 28 days, so `precip_total` has no
    spread and Evidently's correlation display divides by zero (#239)."""
    rng = np.random.default_rng(239)
    reference, current = _table(rng, 200), _table(rng, 28)
    current["precip_total"] = 0.0
    return reference, current


def test_a_dry_month_raises_no_runtime_warning() -> None:
    reference, current = _dry_month()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        drift.report(reference, current, dict.fromkeys(drift.DRIFT_COLUMNS, 0.5))
    assert [str(w.message) for w in caught if issubclass(w.category, RuntimeWarning)] == []


def test_a_dry_months_distances_are_those_computed_with_the_warning_left_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reference, current = _dry_month()
    quiet = drift.column_distances(reference, current)
    monkeypatch.setattr(drift, "zero_spread_quiet", contextlib.nullcontext)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        loud = drift.column_distances(reference, current)
    runtime = {str(w.message) for w in caught if issubclass(w.category, RuntimeWarning)}
    assert runtime == {"invalid value encountered in divide"}
    assert quiet == loud
    assert all(math.isfinite(d) for d in quiet.values())

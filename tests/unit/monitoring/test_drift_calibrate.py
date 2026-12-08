"""The drift thresholds' calibration (#232, T24; D-086), with a fast stand-in for Evidently.

- Each threshold is the 99th percentile of the calibration windows' distances.
- Weather columns are raised to the GFS-forecast windows' own percentile when that is higher;
  PM columns and the monitor never are (the live PM is the same data as in training).
- A window short of `MIN_DAYS` days is skipped and counted, never scored.
- Each planted break changes only its own columns.
"""

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from airwatch.features.build import PM_FEATURES, WEATHER_FEATURES
from airwatch.monitoring import drift
from airwatch.monitoring import drift_calibrate as cal

SITES = ("a", "b")


def fake_distance(reference: pd.DataFrame, current: pd.DataFrame) -> dict[str, float]:
    out = {
        c: abs(float(current[c].mean()) - float(reference[c].mean())) for c in drift.DRIFT_NUMERIC
    }
    out["monitor"] = float(current["monitor"].nunique())
    return out


def _table(first: date, last: date, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    days = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    rows = []
    for day in days:
        for site in SITES:
            row: dict[str, object] = {c: float(rng.normal(10, 2)) for c in drift.DRIFT_NUMERIC}
            row |= {"site_id": site, "target_day": day, "monitor": site}
            rows.append(row)
    return pd.DataFrame(rows)


def _frame(values: dict[str, list[float]]) -> pd.DataFrame:
    n = len(next(iter(values.values())))
    base = {c: [0.1] * n for c in drift.DRIFT_COLUMNS}
    return pd.DataFrame(base | values)


def test_each_threshold_is_the_99th_percentile_of_the_calibration_windows() -> None:
    temps = [float(i) for i in range(101)]
    era5 = _frame({"temp_mean": temps})
    gfs = _frame({"temp_mean": [0.0, 0.0]})
    thresholds, raised = cal.thresholds(era5, gfs)
    assert thresholds["temp_mean"] == pytest.approx(99.0)
    assert thresholds["pm_mean_d1"] == pytest.approx(0.1)
    assert raised == ()


def test_weather_is_raised_to_the_gfs_windows_but_pm_and_the_monitor_never_are() -> None:
    era5 = _frame({"wind_speed_mean": [1.0] * 10, "pm_mean_d1": [1.0] * 10, "monitor": [1.0] * 10})
    gfs = _frame({"wind_speed_mean": [3.0] * 4, "pm_mean_d1": [5.0] * 4, "monitor": [5.0] * 4})
    thresholds, raised = cal.thresholds(era5, gfs)
    assert thresholds["wind_speed_mean"] == pytest.approx(3.0)
    assert thresholds["pm_mean_d1"] == pytest.approx(1.0)
    assert thresholds["monitor"] == pytest.approx(1.0)
    assert raised == ("wind_speed_mean",)


def test_a_lower_gfs_percentile_never_lowers_a_threshold() -> None:
    era5 = _frame({"temp_mean": [2.0] * 5})
    thresholds, raised = cal.thresholds(era5, _frame({"temp_mean": [1.0] * 5}))
    assert thresholds["temp_mean"] == pytest.approx(2.0)
    assert raised == ()


def test_a_window_short_of_min_days_is_skipped_and_counted() -> None:
    dev = _table(date(2014, 1, 1), date(2016, 12, 31))
    gaps = dev[~pd.to_datetime(dev["target_day"]).between("2016-02-05", "2016-02-13")]
    ends = [date(2016, 2, 14), date(2016, 5, 1)]
    distances, skipped = cal.window_distances(dev, gaps, ends, fake_distance)
    assert list(distances.index) == [date(2016, 5, 1)]
    assert skipped == 1
    assert drift.window_days(drift.current_window(gaps, ends[0])) == drift.MIN_DAYS - 1


def test_the_reference_holds_only_earlier_years_of_the_same_season() -> None:
    seen: list[pd.DataFrame] = []

    def spy(reference: pd.DataFrame, current: pd.DataFrame) -> dict[str, float]:
        seen.append(reference)
        return fake_distance(reference, current)

    dev = _table(date(2013, 1, 1), date(2016, 12, 31))
    cal.window_distances(dev, dev, [date(2016, 7, 3)], spy)
    years = {d.year for d in seen[0]["target_day"]}
    assert years == {2013, 2014, 2015}
    assert len(drift.season_reference(seen[0], date(2016, 7, 3))) == len(seen[0])


def test_the_calibration_drops_every_row_after_the_development_period() -> None:
    table = _table(date(2024, 12, 30), date(2025, 1, 2))
    kept = cal.development(table)
    assert max(kept["target_day"]) == date(2024, 12, 31)


def test_the_calibration_drops_rows_missing_a_drift_input() -> None:
    table = _table(date(2020, 1, 1), date(2020, 1, 3))
    table.loc[0, "rh_mean"] = np.nan
    assert len(cal.development(table)) == len(table) - 1


@pytest.mark.parametrize("name", sorted(cal.BREAKS))
def test_each_planted_break_changes_only_its_own_columns(name: str) -> None:
    table = _table(date(2020, 6, 1), date(2020, 6, 10))
    broken = cal.BREAKS[name].apply(table.copy())
    changed = {c for c in drift.DRIFT_COLUMNS if not broken[c].equals(table[c])}
    assert changed == set(cal.BREAKS[name].columns)


def test_the_breaks_cover_weather_pm_and_one_monitor() -> None:
    columns = {c for b in cal.BREAKS.values() for c in b.columns}
    assert columns & set(WEATHER_FEATURES)
    assert columns & set(PM_FEATURES)
    assert "none" not in cal.BREAKS


def test_a_flag_rate_counts_windows_with_any_column_over() -> None:
    thresholds = dict.fromkeys(drift.DRIFT_COLUMNS, 1.0)
    distances = _frame({"temp_mean": [0.5, 1.0, 2.0, 0.0]})
    assert cal.flag_rate(distances, thresholds) == pytest.approx(0.5)


def test_an_empty_set_of_windows_has_no_flag_rate() -> None:
    thresholds = dict.fromkeys(drift.DRIFT_COLUMNS, 1.0)
    assert cal.flag_rate(_frame({"temp_mean": []}), thresholds) is None

"""The drift thresholds' calibration (#232, T24; D-086), with a fast stand-in for Evidently.

- Each threshold is the 99th percentile of the calibration windows' distances.
- Weather columns are raised to the GFS-forecast windows' own percentile when that is higher;
  PM columns and the monitor never are (the live PM is the same data as in training).
- A window short of `MIN_DAYS` days is skipped and counted, never scored.
- Each planted break changes only its own columns.
"""

import hashlib
import json
from collections.abc import Callable, Iterable, Iterator
from dataclasses import asdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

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


def test_a_window_of_exactly_min_days_is_scored() -> None:
    dev = _table(date(2014, 1, 1), date(2016, 12, 31))
    gaps = dev[~pd.to_datetime(dev["target_day"]).between("2016-02-06", "2016-02-13")]
    distances, skipped = cal.window_distances(dev, gaps, [date(2016, 2, 14)], fake_distance)
    assert drift.window_days(drift.current_window(gaps, date(2016, 2, 14))) == drift.MIN_DAYS
    assert (len(distances), skipped) == (1, 0)


def test_window_ends_are_every_seventh_day_up_to_the_last() -> None:
    assert cal.window_ends(date(2024, 1, 7), date(2024, 1, 28)) == [
        date(2024, 1, 7),
        date(2024, 1, 14),
        date(2024, 1, 21),
        date(2024, 1, 28),
    ]
    assert cal.window_ends(date(2024, 1, 7), date(2024, 1, 20)) == [
        date(2024, 1, 7),
        date(2024, 1, 14),
    ]
    assert cal.window_ends(date(2024, 1, 7), date(2024, 1, 7)) == [date(2024, 1, 7)]


def test_a_gap_outside_the_drift_inputs_keeps_the_row() -> None:
    table = _table(date(2020, 1, 1), date(2020, 1, 3)).assign(doy_sin=0.5)
    table.loc[0, "doy_sin"] = np.nan
    assert len(cal.development(table)) == len(table)


def test_window_columns_come_in_the_rules_order_whatever_the_distance_returns() -> None:
    def reversed_distance(reference: pd.DataFrame, current: pd.DataFrame) -> dict[str, float]:
        return dict(reversed(fake_distance(reference, current).items()))

    dev = _table(date(2014, 1, 1), date(2016, 12, 31))
    distances, _ = cal.window_distances(dev, dev, [date(2016, 5, 1)], reversed_distance)
    assert tuple(distances.columns) == drift.DRIFT_COLUMNS


def _site_rows() -> pd.DataFrame:
    rows = []
    for site, base in (("b", 20.0), ("a", 10.0)):
        row: dict[str, object] = dict.fromkeys(drift.DRIFT_NUMERIC, base)
        rows.append(row | {"site_id": site, "target_day": date(2020, 6, 1), "monitor": site})
    return pd.DataFrame(rows)


@pytest.mark.parametrize(
    ("name", "column", "expected"),
    [
        ("temp_fahrenheit", "temp_mean", [68.0, 50.0]),
        ("temp_fahrenheit", "temp_max", [68.0, 50.0]),
        ("pm_x2", "pm_max_d1", [40.0, 20.0]),
        ("pm_x1.3", "pm_mean_7d", [26.0, 13.0]),
        ("pressure_x100", "pressure_mean", [2000.0, 1000.0]),
        ("rh_fraction", "rh_mean", [0.2, 0.1]),
        ("weather_plus_1sd", "cloud_mean", [20.0 + np.std([20.0, 10.0], ddof=1), 17.0710678]),
        ("one_monitor_pm_zero", "pm_mean_d1", [20.0, 0.0]),
        ("one_monitor_pm_zero", "pm_hours_d1", [20.0, 10.0]),
    ],
)
def test_each_planted_break_sets_the_values_it_names(
    name: str, column: str, expected: list[float]
) -> None:
    broken = cal.BREAKS[name].apply(_site_rows())
    assert list(broken[column]) == pytest.approx(expected)


SMALL = cal.Periods(
    era5_calibration=(date(2023, 3, 5), date(2023, 8, 27)),
    era5_holdout=(date(2024, 3, 3), date(2024, 3, 10)),
    gfs_calibration=(date(2024, 5, 5), date(2024, 6, 30)),
    gfs_holdout=(date(2024, 9, 1), date(2024, 9, 8)),
)


def sized_distance(reference: pd.DataFrame, current: pd.DataFrame) -> dict[str, float]:
    """A plain window scores exactly 1 / its last day's ordinal, smaller for every later
    window, so on the constant tables below no holdout window (each later than its calibration
    windows) ties or passes a calibration one."""
    base = 1.0 / max(current["target_day"]).toordinal()
    out = {c: base + abs(float(current[c].mean()) - float(reference[c].mean())) for c in NUMERIC}
    return out | {"monitor": base}


NUMERIC = drift.DRIFT_NUMERIC


def _payload() -> dict[str, Any]:
    dev = _table(date(2021, 1, 1), date(2024, 12, 31)).assign(**dict.fromkeys(NUMERIC, 10.0))
    gfs = dev.assign(wind_speed_mean=60.0)
    return cal.calibrate(dev, gfs, sized_distance, SMALL)


def test_the_calibration_states_its_rule_periods_and_counts() -> None:
    payload = _payload()
    assert set(payload) == {
        "rule",
        "periods",
        "windows",
        "skipped",
        "thresholds",
        "raised_for_gfs",
        "flag_rates",
    }
    assert payload["rule"] == {
        "window_days": 28,
        "season_days": 30,
        "min_days": 20,
        "quantile": 0.99,
        "numeric_method": "wasserstein",
        "categorical_method": "jensenshannon",
        "flag": "any one column at or over its threshold",
    }
    assert payload["periods"] == {
        "era5_calibration": ["2023-03-05", "2023-08-27"],
        "era5_holdout": ["2024-03-03", "2024-03-10"],
        "gfs_calibration": ["2024-05-05", "2024-06-30"],
        "gfs_holdout": ["2024-09-01", "2024-09-08"],
    }
    assert payload["windows"] == {
        "era5_calibration": 26,
        "gfs_calibration": 9,
        "era5_holdout": 2,
        "gfs_holdout": 2,
    }
    assert payload["skipped"] == dict.fromkeys(
        ("era5_calibration", "gfs_calibration", "era5_holdout", "gfs_holdout"), 0
    )


def test_gfs_windows_read_the_gfs_table() -> None:
    payload = _payload()
    assert payload["raised_for_gfs"] == ["wind_speed_mean"]
    assert payload["thresholds"]["wind_speed_mean"] > 50.0
    assert payload["thresholds"]["temp_mean"] < 1.0


def test_the_flag_rates_cover_no_change_and_every_break_each_on_its_own_windows() -> None:
    rates = _payload()["flag_rates"]
    assert set(rates) == {"era5_holdout", "gfs_holdout"}
    for windows in rates.values():
        assert windows == {"none": 0.0} | dict.fromkeys(cal.BREAKS, 1.0) | {
            "weather_plus_1sd": 0.0
        }, "a constant column's SD is 0, so that break changes nothing here"


def test_the_committed_thresholds_came_from_this_calibration() -> None:
    committed = json.loads(drift.THRESHOLDS_FILE.read_text(encoding="utf-8"))
    payload = _payload()
    assert set(committed) == {"decision", "made_by", "evidently", "inputs", *payload}
    assert committed["rule"] == payload["rule"]
    assert committed["periods"] == {
        k: [d.isoformat() for d in v] for k, v in asdict(cal.PERIODS).items()
    }
    assert set(committed["flag_rates"]["era5_holdout"]) == {"none", *cal.BREAKS}


def test_a_map_that_loses_a_window_is_refused() -> None:
    def lossy(func: Callable[[Any], Any], tasks: Iterable[Any]) -> Iterator[Any]:
        return map(func, list(tasks)[1:])

    dev = _table(date(2021, 1, 1), date(2024, 12, 31))
    with pytest.raises(ValueError, match=r"^zip\(\) argument 2 is shorter than argument 1$"):
        cal.calibrate(dev, dev, sized_distance, SMALL, map_=lossy)


def test_a_window_kind_other_than_era5_or_gfs_is_refused() -> None:
    dev = _table(date(2021, 1, 1), date(2024, 12, 31))
    with pytest.raises(KeyError, match=r"^'GFS'$"):
        cal._task(dev, dev, sized_distance, ("GFS", None, date(2024, 5, 5)))


def test_each_input_is_recorded_by_its_files_sha256(tmp_path: Path) -> None:
    """The thresholds file names its inputs by their bytes' hash (#350; D-110: not wiring)."""
    path = tmp_path / "features.parquet"
    path.write_bytes(b"the feature table's bytes")
    assert cal._sha256(path) == hashlib.sha256(b"the feature table's bytes").hexdigest()

"""The weekly drift rule's pure parts (#232, T24; D-013, D-086): no Evidently is loaded here.

- The current window is the 28 days ending on the run's day, both ends as stated.
- The reference is the same season of the training years: within 44 days of the window's
  middle, across the turn of the year.
- A column drifts when its distance reaches its threshold (`>=`, Evidently's own comparison);
  one drifted column is a flag.
- The thresholds file covers exactly the drift columns, never a calendar one.
"""

import json
import math
import warnings
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from airwatch.features.build import CALENDAR_FEATURES, PM_FEATURES, WEATHER_FEATURES
from airwatch.monitoring import drift
from airwatch.monitoring.drift import DriftRuleError


def _rows(days: list[date], sites: tuple[str, ...] = ("a", "b")) -> pd.DataFrame:
    return pd.DataFrame(
        [{"site_id": s, "target_day": d, "monitor": s} for d in days for s in sites]
    )


def _span(first: date, last: date) -> list[date]:
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def test_the_drift_columns_are_the_pm_and_weather_inputs_and_the_monitor() -> None:
    assert (*PM_FEATURES, *WEATHER_FEATURES) == drift.DRIFT_NUMERIC
    assert (*PM_FEATURES, *WEATHER_FEATURES, "monitor") == drift.DRIFT_COLUMNS
    assert not set(drift.DRIFT_COLUMNS) & set(CALENDAR_FEATURES)


def test_the_window_is_the_28_days_ending_on_its_last_day() -> None:
    end = date(2026, 12, 14)
    rows = _rows(_span(date(2026, 11, 1), date(2026, 12, 20)))
    window = drift.current_window(rows, end)
    assert sorted(set(window["target_day"])) == _span(date(2026, 11, 17), end)
    assert len(window) == 28 * 2


def test_the_window_counts_the_days_it_holds() -> None:
    days = [d for d in _span(date(2026, 11, 17), date(2026, 12, 14)) if d.day % 3]
    window = drift.current_window(_rows(days), date(2026, 12, 14))
    assert drift.window_days(window) == len(days)


@pytest.mark.parametrize(
    ("day", "kept"),
    [
        (date(2019, 11, 30) - timedelta(days=44), True),
        (date(2019, 11, 30) - timedelta(days=45), False),
        (date(2019, 11, 30) + timedelta(days=44), True),
        (date(2019, 11, 30) + timedelta(days=45), False),
        (date(2012, 11, 30), True),
    ],
)
def test_the_season_is_44_days_either_side_of_the_window_middle(day: date, kept: bool) -> None:
    end = date(2026, 12, 14)
    assert end - timedelta(days=drift.WINDOW_DAYS // 2) == date(2026, 11, 30)
    reference = _rows([day])
    assert (len(drift.season_reference(reference, end)) > 0) is kept


def test_the_season_wraps_across_the_turn_of_the_year() -> None:
    end = date(2027, 1, 14)
    days = [date(2015, 2, 13), date(2015, 2, 14), date(2014, 11, 17), date(2014, 11, 16)]
    kept = drift.season_reference(_rows(days, ("a",)), end)
    assert sorted(kept["target_day"]) == [date(2014, 11, 17), date(2015, 2, 13)]


def test_a_leap_day_middle_falls_on_february_28_in_other_years() -> None:
    end = date(2028, 3, 14)
    assert end - timedelta(days=drift.WINDOW_DAYS // 2) == date(2028, 2, 29)
    days = [date(2021, 1, 14), date(2021, 1, 15), date(2021, 4, 13), date(2021, 4, 14)]
    kept = drift.season_reference(_rows(days, ("a",)), end)
    assert sorted(kept["target_day"]) == [date(2021, 1, 15), date(2021, 4, 13)]


def _thresholds(value: float = 1.0) -> dict[str, float]:
    return dict.fromkeys(drift.DRIFT_COLUMNS, value)


def test_a_column_at_its_threshold_drifts_as_evidently_counts_it() -> None:
    distances = _thresholds(0.5)
    distances["temp_mean"] = 1.0
    distances["rh_mean"] = math.nextafter(1.0, 0.0)
    assert drift.drifted(distances, _thresholds()) == ("temp_mean",)


def test_drifted_columns_come_in_the_rules_order() -> None:
    distances = _thresholds(2.0)
    assert drift.drifted(distances, _thresholds()) == drift.DRIFT_COLUMNS


def test_one_drifted_column_is_a_flag_and_none_is_not() -> None:
    assert drift.is_flag(("pressure_mean",))
    assert not drift.is_flag(())


def test_a_distance_missing_for_a_column_is_refused_and_named() -> None:
    distances = _thresholds(0.5)
    del distances["monitor"]
    with pytest.raises(DriftRuleError, match="no distance for monitor"):
        drift.drifted(distances, _thresholds())


def _write(tmp_path: Path, thresholds: dict[str, object]) -> Path:
    path = tmp_path / "t.json"
    path.write_text(json.dumps({"thresholds": thresholds}), encoding="utf-8")
    return path


def test_the_committed_thresholds_cover_exactly_the_drift_columns() -> None:
    thresholds = drift.load_thresholds()
    assert tuple(thresholds) == drift.DRIFT_COLUMNS
    assert all(math.isfinite(v) and v > 0 for v in thresholds.values())


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda t: t.pop("temp_mean"), "missing: temp_mean"),
        (lambda t: t.update(doy_sin=1.0), "not drift columns: doy_sin"),
        (lambda t: t.update(rh_mean=0.0), "rh_mean is not a positive finite number"),
        (lambda t: t.update(rh_mean=float("inf")), "rh_mean is not a positive finite number"),
        (lambda t: t.update(rh_mean="1"), "rh_mean is not a positive finite number"),
        (lambda t: t.update(rh_mean=True), "rh_mean is not a positive finite number"),
    ],
)
def test_a_wrong_thresholds_file_is_refused_and_says_why(
    tmp_path: Path, change: Callable[[dict[str, object]], object], reason: str
) -> None:
    thresholds: dict[str, object] = dict(_thresholds())
    change(thresholds)
    with pytest.raises(DriftRuleError, match=reason):
        drift.load_thresholds(_write(tmp_path, thresholds))


def test_a_shuffled_index_selects_the_same_rows() -> None:
    rows = _rows(_span(date(2018, 9, 1), date(2019, 12, 20)))
    shuffled = rows.set_axis([7 * i + 3 for i in range(len(rows))][::-1])
    end = date(2019, 12, 14)
    for select in (drift.current_window, drift.season_reference):
        plain = select(rows, end)
        moved = select(shuffled, end)
        assert list(moved["target_day"]) == list(plain["target_day"])
        assert list(moved.index) == list(shuffled.index[rows.index.isin(plain.index)])


def test_every_missing_distance_is_named() -> None:
    distances = _thresholds(0.5)
    del distances["monitor"], distances["rh_mean"]
    with pytest.raises(DriftRuleError, match=r"no distance for rh_mean, monitor$"):
        drift.drifted(distances, _thresholds())


def test_every_missing_or_extra_threshold_is_named(tmp_path: Path) -> None:
    thresholds: dict[str, object] = dict(_thresholds())
    del thresholds["temp_mean"], thresholds["pm_max_d1"]
    with pytest.raises(DriftRuleError, match=r"missing: pm_max_d1, temp_mean$"):
        drift.load_thresholds(_write(tmp_path, thresholds))
    thresholds = {**_thresholds(), "year": 1.0, "doy_sin": 1.0}
    with pytest.raises(DriftRuleError, match=r"not drift columns: doy_sin, year$"):
        drift.load_thresholds(_write(tmp_path, thresholds))


class _Snapshot:
    def __init__(self, metrics: list[dict[str, object]]) -> None:
        self.metrics = metrics

    def dict(self) -> dict[str, object]:
        return {"metrics": self.metrics}


def test_a_report_without_its_drifted_column_count_is_refused() -> None:
    with pytest.raises(DriftRuleError, match=r"^the report holds 0 drifted-column counts, not 1$"):
        drift.report_drift_count(_Snapshot([]))


def test_a_december_day_is_in_season_for_a_january_middle() -> None:
    """The window ending 2027-02-03 has its middle on 01-20, so 44 days reach back to 12-07."""
    rows = _rows([date(2014, 12, 6), date(2014, 12, 7), date(2015, 3, 5), date(2015, 3, 6)], ("a",))
    kept = drift.season_reference(rows, date(2027, 2, 3))
    assert list(kept["target_day"]) == [date(2014, 12, 7), date(2015, 3, 5)]


@pytest.mark.parametrize("broken", [math.nan, math.inf, -math.inf], ids=["nan", "inf", "-inf"])
def test_a_distance_that_is_not_a_finite_number_is_refused_and_named(broken: float) -> None:
    """`nan >= threshold` is False, so without the refusal a broken column would never drift."""
    distances = _thresholds(0.5)
    distances["precip_total"] = broken
    with pytest.raises(DriftRuleError, match=r"^distance for precip_total is not a finite number$"):
        drift.drifted(distances, _thresholds())


def test_every_non_finite_distance_is_named_in_the_rules_order() -> None:
    distances = _thresholds(0.5)
    distances["monitor"], distances["temp_mean"] = math.nan, math.inf
    with pytest.raises(DriftRuleError, match=r"^distance for temp_mean, monitor is not a finite"):
        drift.drifted(distances, _thresholds())


def _flat_corrcoef() -> None:
    np.corrcoef(np.array([[1.0, 2.0, 3.0], [0.0, 0.0, 0.0]]))


def test_the_quiet_block_hides_numpys_zero_spread_corrcoef_warning() -> None:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with drift.zero_spread_quiet():
            _flat_corrcoef()
    assert caught == []


def test_numpys_zero_spread_warning_still_shows_outside_the_quiet_block() -> None:
    """Under the suite's `error` filter, not `pytest.warns`: its own `always` filter would
    outrank one the block failed to remove."""
    with drift.zero_spread_quiet():
        pass
    with pytest.raises(RuntimeWarning, match=r"^invalid value encountered in divide$"):
        _flat_corrcoef()


@pytest.mark.parametrize(
    ("emit", "category", "message"),
    [
        (lambda: np.cov(np.array([[1e200, -1e200, 0.0]])), RuntimeWarning, "overflow"),
        (lambda: np.array([1.0]) / np.array([0.0]), RuntimeWarning, "divide by zero"),
        (lambda: np.array([0.0]) / np.array([0.0]), RuntimeWarning, "invalid value"),
        (lambda: warnings.warn("other", UserWarning, stacklevel=1), UserWarning, "other"),
    ],
    ids=[
        "same-numpy-module-other-message",
        "numpy-divide-by-zero",
        "same-message-from-our-code",
        "another-category",
    ],
)
def test_any_other_warning_still_shows_inside_the_quiet_block(
    emit: Callable[[], object], category: type[Warning], message: str
) -> None:
    with drift.zero_spread_quiet(), pytest.raises(category, match=message):
        emit()

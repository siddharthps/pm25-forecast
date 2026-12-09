"""The weekly input-drift rule (#232, T24; D-013, D-086).

Each week, the model's live inputs over the last `WINDOW_DAYS` days (the current window) are
compared with the training rows of the same season (the reference): every training year's
rows within `SEASON_DAYS` + `WINDOW_DAYS` // 2 days of the window's middle, across the turn of
the year. A window middle of 29 February falls on 28 February in other years.

The columns are the PM and weather inputs and the monitor mix; the calendar features always
drift by construction and are left out (D-013). Each column's distance is Evidently's, by a
frozen method: the normed Wasserstein distance for numbers, the Jensen-Shannon distance for the
monitor. A column drifts when its distance reaches its own frozen threshold (`>=`, as Evidently
compares), and one drifted column is a flag. The thresholds come from `drift_calibrate`, run
once on development data only, and are never re-tuned after a live result (D-086).

The rule itself loads no Evidently; `report` and `column_distances` do, through
`evidently_compat`. A distance that is not a finite number is refused, never compared: `nan >=`
any threshold is False, so such a column would never drift (#239).
"""

import json
import math
import warnings
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from airwatch.errors import ReportableError
from airwatch.features.build import PM_FEATURES, WEATHER_FEATURES
from airwatch.monitoring.evidently_compat import load_evidently

__all__ = [
    "CATEGORICAL_METHOD",
    "DRIFT_CATEGORICAL",
    "DRIFT_COLUMNS",
    "DRIFT_NUMERIC",
    "MIN_DAYS",
    "NUMERIC_METHOD",
    "SEASON_DAYS",
    "THRESHOLDS_FILE",
    "WINDOW_DAYS",
    "DriftRuleError",
    "column_distances",
    "complete_rows",
    "current_window",
    "drifted",
    "is_flag",
    "load_thresholds",
    "report",
    "report_distances",
    "report_drift_count",
    "season_reference",
    "window_days",
    "zero_spread_quiet",
]

DRIFT_NUMERIC = (*PM_FEATURES, *WEATHER_FEATURES)
DRIFT_CATEGORICAL = ("monitor",)
DRIFT_COLUMNS = (*DRIFT_NUMERIC, *DRIFT_CATEGORICAL)
WINDOW_DAYS = 28
SEASON_DAYS = 30
MIN_DAYS = 20
NUMERIC_METHOD = "wasserstein"
CATEGORICAL_METHOD = "jensenshannon"
THRESHOLDS_FILE = Path(__file__).with_name("drift_thresholds.json")


class DriftRuleError(ReportableError):
    """The drift rule's inputs break one of its own rules (column names only, never values)."""


def _days(rows: pd.DataFrame) -> pd.Series:
    return pd.to_datetime(rows["target_day"]).dt.date


def complete_rows(rows: pd.DataFrame) -> pd.DataFrame:
    """The rows with every numeric drift input present, their `target_day` as dates.

    The calibration's windows and reference hold only such rows, so the live window must too.
    """
    kept = rows.dropna(subset=list(DRIFT_NUMERIC))
    return kept.assign(target_day=_days(kept))


def current_window(rows: pd.DataFrame, end: date) -> pd.DataFrame:
    """The rows of the `WINDOW_DAYS` days ending on `end`, both ends included."""
    days = _days(rows)
    return rows[(days > end - timedelta(days=WINDOW_DAYS)) & (days <= end)]


def window_days(rows: pd.DataFrame) -> int:
    """How many distinct days the rows hold."""
    return int(_days(rows).nunique())


def _middle(end: date) -> date:
    return end - timedelta(days=WINDOW_DAYS // 2)


def _anniversary(middle: date, year: int) -> date:
    try:
        return middle.replace(year=year)
    except ValueError:
        return date(year, 2, 28)


def _season_gap(day: date, middle: date) -> int:
    years = (day.year - 1, day.year, day.year + 1)
    return min(abs((day - _anniversary(middle, y)).days) for y in years)


def season_reference(reference: pd.DataFrame, end: date) -> pd.DataFrame:
    """The reference rows within the season of the window ending on `end`, in any year."""
    middle = _middle(end)
    reach = SEASON_DAYS + WINDOW_DAYS // 2
    days = _days(reference)
    gaps = {day: _season_gap(day, middle) for day in days.unique()}
    return reference[days.map(gaps) <= reach]


def drifted(distances: Mapping[str, float], thresholds: Mapping[str, float]) -> tuple[str, ...]:
    """The columns whose distance reaches their threshold, in `DRIFT_COLUMNS` order."""
    missing = [c for c in DRIFT_COLUMNS if c not in distances]
    if missing:
        raise DriftRuleError(f"no distance for {', '.join(missing)}")
    broken = [c for c in DRIFT_COLUMNS if not math.isfinite(distances[c])]
    if broken:
        raise DriftRuleError(f"distance for {', '.join(broken)} is not a finite number")
    return tuple(c for c in DRIFT_COLUMNS if distances[c] >= thresholds[c])


def is_flag(columns: tuple[str, ...]) -> bool:
    """One drifted column is a flag (D-086)."""
    return len(columns) >= 1


def _positive_finite(value: object) -> bool:
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value > 0
    )


def load_thresholds(path: Path = THRESHOLDS_FILE) -> dict[str, float]:
    """The frozen thresholds, refused unless they cover exactly the drift columns."""
    thresholds = json.loads(path.read_text(encoding="utf-8"))["thresholds"]
    missing = [c for c in DRIFT_COLUMNS if c not in thresholds]
    if missing:
        raise DriftRuleError(f"thresholds missing: {', '.join(missing)}")
    extra = sorted(set(thresholds) - set(DRIFT_COLUMNS))
    if extra:
        raise DriftRuleError(
            f"thresholds for columns that are not drift columns: {', '.join(extra)}"
        )
    for column in DRIFT_COLUMNS:
        if not _positive_finite(thresholds[column]):
            raise DriftRuleError(f"threshold for {column} is not a positive finite number")
    return {c: float(thresholds[c]) for c in DRIFT_COLUMNS}


def _dataset(rows: pd.DataFrame) -> Any:
    evidently = load_evidently()
    definition = evidently.DataDefinition(
        numerical_columns=list(DRIFT_NUMERIC), categorical_columns=list(DRIFT_CATEGORICAL)
    )
    return evidently.Dataset.from_pandas(rows[list(DRIFT_COLUMNS)], data_definition=definition)


@contextmanager
def zero_spread_quiet() -> Iterator[None]:
    """Hides numpy's "invalid value encountered in divide" from `np.corrcoef`'s own module only.

    Evidently's legacy drift code correlates every numeric column for its display before it
    scores any; a column with no spread (`precip_total` in a dry month) divides by zero there.
    The distances never read that matrix (#239). Every other warning still shows.
    """
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="invalid value encountered in divide",
            category=RuntimeWarning,
            module=r"numpy\.lib\._function_base_impl$",
        )
        yield


def report(reference: pd.DataFrame, current: pd.DataFrame, thresholds: Mapping[str, float]) -> Any:
    """Evidently's drift report on the frozen columns, methods and thresholds (a Snapshot)."""
    evidently = load_evidently()
    presets = load_evidently("evidently.presets")
    preset = presets.DataDriftPreset(
        columns=list(DRIFT_COLUMNS),
        num_method=NUMERIC_METHOD,
        cat_method=CATEGORICAL_METHOD,
        per_column_threshold={c: float(thresholds[c]) for c in DRIFT_COLUMNS},
    )
    with zero_spread_quiet():
        return evidently.Report([preset]).run(
            current_data=_dataset(current), reference_data=_dataset(reference)
        )


def _metrics(snapshot: Any) -> list[dict[str, Any]]:
    metrics: list[dict[str, Any]] = snapshot.dict()["metrics"]
    return metrics


def report_distances(snapshot: Any) -> dict[str, float]:
    """Each drift column's distance, as the report states it."""
    found = {
        m["config"]["column"]: float(m["value"])
        for m in _metrics(snapshot)
        if m["config"]["type"] == "evidently:metric_v2:ValueDrift"
    }
    return {c: found[c] for c in DRIFT_COLUMNS if c in found}


def report_drift_count(snapshot: Any) -> int:
    """How many columns the report itself calls drifted."""
    counts = [
        m["value"]["count"]
        for m in _metrics(snapshot)
        if m["config"]["type"] == "evidently:metric_v2:DriftedColumnsCount"
    ]
    if len(counts) != 1:
        raise DriftRuleError(f"the report holds {len(counts)} drifted-column counts, not 1")
    return int(counts[0])


def column_distances(reference: pd.DataFrame, current: pd.DataFrame) -> dict[str, float]:
    """Evidently's distance for every drift column (the thresholds don't change them)."""
    placeholder = dict.fromkeys(DRIFT_COLUMNS, 1.0)
    return report_distances(report(reference, current, placeholder))

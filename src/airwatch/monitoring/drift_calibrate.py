"""The drift thresholds, calibrated once on development data (#232, T24; D-086).

Evidently's defaults flag every normal week of our history: a 28-day window holds only about 28
independent days of the city's weather, so its distance from 16 years is large by chance. So each
column's threshold comes from our own normal windows, by the frozen rule:

- **Windows:** each Sunday's `drift.WINDOW_DAYS`-day window, against the same season
  (`drift.season_reference`) of the development years before the window's year, as the live
  check compares with the training years before it. A window short of `drift.MIN_DAYS` days is
  skipped and counted.
- **Thresholds:** each column's `QUANTILE` (99th percentile) of the ERA5 calibration windows'
  distances (2016 to 2020). The live run feeds GFS forecasts where training had ERA5 (D-077), so a
  weather column is raised to the GFS-archive calibration windows' own percentile (February to
  July 2024) when that is higher; PM and the monitor are never raised.
- **Measured, never tuned on:** the flag rate (any one column over) on held-apart windows, ERA5
  2021 to 2024 and GFS August to December 2024, with no change and with each planted break.

No row after `DEV_LAST` (2024-12-31) is read (D-008). The distances are Evidently's own
(`drift.column_distances`), the same code path as the live report. The script writes
`drift.THRESHOLDS_FILE` with its inputs' sha256, so a rerun can be checked against it.

    uv run python -m airwatch.monitoring.drift_calibrate   # about 9 min on 12 CPUs; reads only
"""

import hashlib
import json
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from functools import partial
from typing import Any

import numpy as np
import pandas as pd

from airwatch.features.build import WEATHER_FEATURES
from airwatch.features.history import DEV_LAST
from airwatch.monitoring import drift

__all__ = [
    "BREAKS",
    "PERIODS",
    "QUANTILE",
    "Break",
    "Periods",
    "calibrate",
    "development",
    "flag_rate",
    "thresholds",
    "window_distances",
]

QUANTILE = 0.99
Distance = Callable[[pd.DataFrame, pd.DataFrame], dict[str, float]]
Mapper = Callable[[Callable[[Any], Any], Iterable[Any]], Iterator[Any]]


@dataclass(frozen=True)
class Periods:
    """The first and last window end of each set of windows."""

    era5_calibration: tuple[date, date]
    era5_holdout: tuple[date, date]
    gfs_calibration: tuple[date, date]
    gfs_holdout: tuple[date, date]


PERIODS = Periods(
    era5_calibration=(date(2016, 1, 10), date(2020, 12, 27)),
    era5_holdout=(date(2021, 1, 3), date(2024, 12, 29)),
    gfs_calibration=(date(2024, 2, 4), date(2024, 7, 28)),
    gfs_holdout=(date(2024, 8, 4), date(2024, 12, 29)),
)


@dataclass(frozen=True)
class Break:
    """A planted pipeline mistake: the columns it changes and how."""

    columns: tuple[str, ...]
    change: Callable[[pd.DataFrame], dict[str, Any]]

    def apply(self, rows: pd.DataFrame) -> pd.DataFrame:
        return rows.assign(**self.change(rows))


PM_VALUES = ("pm_mean_d1", "pm_mean_d2", "pm_mean_d3", "pm_mean_7d", "pm_max_d1")


def _pm_x2(rows: pd.DataFrame) -> dict[str, Any]:
    return {c: rows[c] * 2.0 for c in PM_VALUES}


def _pm_x1_3(rows: pd.DataFrame) -> dict[str, Any]:
    return {c: rows[c] * 1.3 for c in PM_VALUES}


def _pressure_x100(rows: pd.DataFrame) -> dict[str, Any]:
    return {"pressure_mean": rows["pressure_mean"] * 100.0}


def _rh_fraction(rows: pd.DataFrame) -> dict[str, Any]:
    return {"rh_mean": rows["rh_mean"] * 0.01}


def _weather_plus_1sd(rows: pd.DataFrame) -> dict[str, Any]:
    return {c: rows[c] + rows[c].std() for c in WEATHER_FEATURES}


def _fahrenheit(rows: pd.DataFrame) -> dict[str, Any]:
    return {c: rows[c] * 1.8 + 32 for c in ("temp_mean", "temp_max")}


def _one_monitor_zero(rows: pd.DataFrame) -> dict[str, Any]:
    first = rows["site_id"] == sorted(rows["site_id"].unique())[0]
    return {c: rows[c].where(~first, 0.0) for c in PM_VALUES}


BREAKS: dict[str, Break] = {
    "temp_fahrenheit": Break(("temp_mean", "temp_max"), _fahrenheit),
    "pm_x2": Break(PM_VALUES, _pm_x2),
    "pm_x1.3": Break(PM_VALUES, _pm_x1_3),
    "pressure_x100": Break(("pressure_mean",), _pressure_x100),
    "rh_fraction": Break(("rh_mean",), _rh_fraction),
    "weather_plus_1sd": Break(WEATHER_FEATURES, _weather_plus_1sd),
    "one_monitor_pm_zero": Break(PM_VALUES, _one_monitor_zero),
}


def development(table: pd.DataFrame) -> pd.DataFrame:
    """The rows dated up to `DEV_LAST` with every drift input present."""
    days = pd.to_datetime(table["target_day"]).dt.date
    kept = table[days <= DEV_LAST].dropna(subset=list(drift.DRIFT_NUMERIC))
    return kept.assign(target_day=pd.to_datetime(kept["target_day"]).dt.date)


def window_ends(first: date, last: date) -> list[date]:
    """Every seventh day from `first` to `last`."""
    return [first + timedelta(days=7 * k) for k in range((last - first).days // 7 + 1)]


def _one_window(
    dev: pd.DataFrame, source: pd.DataFrame, distance: Distance, end: date
) -> dict[str, float] | None:
    current = drift.current_window(source, end)
    if drift.window_days(current) < drift.MIN_DAYS:
        return None
    earlier = dev[[d.year < end.year for d in dev["target_day"]]]
    return distance(drift.season_reference(earlier, end), current)


def window_distances(
    dev: pd.DataFrame, source: pd.DataFrame, ends: Iterable[date], distance: Distance
) -> tuple[pd.DataFrame, int]:
    """Each window's distances (indexed by its end), and how many windows were too short."""
    found = {end: _one_window(dev, source, distance, end) for end in ends}
    return _collect(found)


def _collect(found: Mapping[date, dict[str, float] | None]) -> tuple[pd.DataFrame, int]:
    kept = {end: d for end, d in found.items() if d is not None}
    frame = pd.DataFrame.from_dict(kept, orient="index", columns=list(drift.DRIFT_COLUMNS))
    return frame, len(found) - len(kept)


def thresholds(
    era5: pd.DataFrame, gfs: pd.DataFrame, quantile: float = QUANTILE
) -> tuple[dict[str, float], tuple[str, ...]]:
    """Each column's threshold, and the weather columns raised for GFS inputs."""
    base = {c: float(era5[c].quantile(quantile)) for c in drift.DRIFT_COLUMNS}
    gfs_q = {c: float(gfs[c].quantile(quantile)) for c in WEATHER_FEATURES}
    raised = tuple(c for c in WEATHER_FEATURES if gfs_q[c] > base[c])
    return base | {c: gfs_q[c] for c in raised}, raised


def flag_rate(distances: pd.DataFrame, chosen: Mapping[str, float]) -> float | None:
    """The share of windows with at least one column over its threshold."""
    if distances.empty:
        return None
    rows = [{str(c): float(v) for c, v in r.items()} for r in distances.to_dict("records")]
    flags = [drift.is_flag(drift.drifted(row, chosen)) for row in rows]
    return float(np.mean(flags))


Task = tuple[str, str | None, date]


def _task(
    dev: pd.DataFrame, gfs: pd.DataFrame, distance: Distance, task: Task
) -> dict[str, float] | None:
    kind, broken, end = task
    source = {"era5": dev, "gfs": gfs}[kind]
    if broken is not None:
        source = BREAKS[broken].apply(source)
    return _one_window(dev, source, distance, end)


def calibrate(
    dev_table: pd.DataFrame,
    gfs_table: pd.DataFrame,
    distance: Distance,
    periods: Periods = PERIODS,
    map_: Mapper = map,
) -> dict[str, Any]:
    """The thresholds and their measured flag rates, as JSON-ready data (no file hashes)."""
    dev, gfs = development(dev_table), development(gfs_table)
    sets = {
        "era5_calibration": ("era5", window_ends(*periods.era5_calibration)),
        "gfs_calibration": ("gfs", window_ends(*periods.gfs_calibration)),
        "era5_holdout": ("era5", window_ends(*periods.era5_holdout)),
        "gfs_holdout": ("gfs", window_ends(*periods.gfs_holdout)),
    }
    tasks: list[Task] = [(kind, None, end) for kind, ends in sets.values() for end in ends]
    for name in ("era5_holdout", "gfs_holdout"):
        kind, ends = sets[name]
        tasks += [(kind, b, end) for b in BREAKS for end in ends]
    results = dict(zip(tasks, map_(partial(_task, dev, gfs, distance), tasks), strict=True))

    def windows(name: str, broken: str | None = None) -> tuple[pd.DataFrame, int]:
        kind, ends = sets[name]
        return _collect({end: results[(kind, broken, end)] for end in ends})

    era5_cal, era5_skipped = windows("era5_calibration")
    gfs_cal, gfs_skipped = windows("gfs_calibration")
    chosen, raised = thresholds(era5_cal, gfs_cal)
    rates: dict[str, dict[str, float | None]] = {}
    counts = {"era5_calibration": len(era5_cal), "gfs_calibration": len(gfs_cal)}
    skipped = {"era5_calibration": era5_skipped, "gfs_calibration": gfs_skipped}
    for name in ("era5_holdout", "gfs_holdout"):
        plain, skipped[name] = windows(name)
        counts[name] = len(plain)
        rates[name] = {"none": flag_rate(plain, chosen)}
        rates[name] |= {b: flag_rate(windows(name, b)[0], chosen) for b in BREAKS}
    return {
        "rule": {
            "window_days": drift.WINDOW_DAYS,
            "season_days": drift.SEASON_DAYS,
            "min_days": drift.MIN_DAYS,
            "quantile": QUANTILE,
            "numeric_method": drift.NUMERIC_METHOD,
            "categorical_method": drift.CATEGORICAL_METHOD,
            "flag": "any one column at or over its threshold",
        },
        "periods": {k: [d.isoformat() for d in v] for k, v in asdict(periods).items()},
        "windows": counts,
        "skipped": skipped,
        "thresholds": chosen,
        "raised_for_gfs": list(raised),
        "flag_rates": rates,
    }


def _sha256(path: Any) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:  # pragma: no cover  (real edges only)
    import os  # noqa: PLC0415
    from concurrent.futures import ProcessPoolExecutor  # noqa: PLC0415

    from airwatch.features.history import GFS_TABLE_NAME, OUT_DIR, TABLE_NAME  # noqa: PLC0415
    from airwatch.monitoring.evidently_compat import load_evidently  # noqa: PLC0415

    evidently = load_evidently()
    paths = {name: OUT_DIR / name for name in (TABLE_NAME, GFS_TABLE_NAME)}
    dev, gfs = (pd.read_parquet(p) for p in paths.values())
    workers = os.cpu_count() or 1
    with ProcessPoolExecutor(workers) as pool:

        def spread(fn: Callable[[Any], Any], items: Iterable[Any]) -> Iterator[Any]:
            listed = list(items)
            return pool.map(fn, listed, chunksize=max(1, len(listed) // (workers * 4)))

        payload = calibrate(dev, gfs, drift.column_distances, map_=spread)
    payload = {
        "decision": "D-086",
        "made_by": "python -m airwatch.monitoring.drift_calibrate",
        "evidently": evidently.__version__,
        "inputs": {name: _sha256(p) for name, p in paths.items()},
    } | payload
    drift.THRESHOLDS_FILE.write_bytes((json.dumps(payload, indent=2) + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

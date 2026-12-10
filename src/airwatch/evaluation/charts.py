"""Charts 2 to 4's data, written beside `results.json` in `results/` (#79; D-044, D-092).

Chart 1 is `results.py`'s. The others, in full precision like it:

- **Chart 2, error by month** (`chart_months.json`): each month of 2025, the headline model's and
  persistence's MAE and the month's row count; a month without rows is kept, with nulls. No
  interval: a month is too few of D-045's blocks, and the year's interval answers how sure.
- **Chart 4, bad-air days** (`chart_bad_air.json`): recall on 2025's days rated Unhealthy for
  Sensitive Groups or worse, for the headline model and the three baselines, each with the days
  it called. Recall and the day count are `training.cv.score`'s (D-009).
- **Chart 3, the live record** (`chart_live.json`): each scored day up to the snapshot, the city
  mean of the issued forecast and of the actual over the monitors scored, the score's own MAE,
  the monitor count and the day's `method`, so the persistence launch days stand apart.

Charts 2 and 4 are test-period values: their builders need T27's key (D-091), so only the single
test read (T27) makes them. Chart 3 is built from the daily scores at the end of T29's window.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from airwatch.errors import ReportableError
from airwatch.evaluation.guard import TestRead, require_key
from airwatch.observations.metadata import TEST_YEAR
from airwatch.training.cv import USG_AQI, score
from airwatch.training.run_models import MODELS

__all__ = ["CHARTS", "RESULTS_DIR", "WRITTEN", "bad_air", "live", "months", "write"]

RESULTS_DIR = Path("results")
WRITTEN = ("chart_months.json", "chart_live.json", "chart_bad_air.json")
CHARTS = ("chart_models.json", *WRITTEN)
BASELINES = ("persistence", "climatology", "cams")


def _test_rows(
    where: str, rows: pd.DataFrame, headline: str, columns: Sequence[str], key: TestRead | None
) -> pd.DataFrame:
    days = pd.to_datetime(pd.Series(rows["target_day"]))
    in_test = days.dt.year == TEST_YEAR
    require_key(where, int(in_test.sum()), key)
    if headline not in MODELS:
        raise ReportableError(f"{where}: {headline} is not a variant")
    for column in columns:
        if column not in rows.columns:
            raise ReportableError(f"{where}: no column {column}")
    outside = int((~in_test).sum())
    if outside:
        raise ReportableError(f"{where}: {outside} rows outside {TEST_YEAR}")
    for column in columns:
        blank = int(rows[column].isna().sum())
        if blank:
            raise ReportableError(f"{where}: {blank} blank values in {column}")
    return rows.assign(month=days.dt.month.to_numpy())


def months(rows: pd.DataFrame, headline: str, *, key: TestRead | None = None) -> dict[str, Any]:
    """Chart 2's data: each month's MAE for `headline` and persistence, and its row count."""
    forecasters = [headline, "persistence"]
    table = _test_rows("chart_months", rows, headline, ["label", *forecasters], key)
    shown = []
    for month in range(1, 13):
        part = table[table["month"] == month]
        y = part["label"].to_numpy(float)
        mae = {
            f: float(np.mean(np.abs(part[f].to_numpy(float) - y))) if len(part) else None
            for f in forecasters
        }
        shown.append({"month": month, "rows": len(part), "mae": mae})
    return {"year": TEST_YEAR, "forecasters": forecasters, "months": shown}


def bad_air(rows: pd.DataFrame, headline: str, *, key: TestRead | None = None) -> dict[str, Any]:
    """Chart 4's data: each forecaster's recall on bad-air days, with the days it called."""
    forecasters = [headline, *BASELINES]
    table = _test_rows("chart_bad_air", rows, headline, ["label", *forecasters], key)
    y = table["label"].to_numpy(float)
    base = table["persistence"].to_numpy(float)
    scores = {name: score(y, table[name].to_numpy(float), base) for name in forecasters}
    days = scores[headline]["usg_days"]
    bars = []
    for name, scored in scores.items():
        recall = None if days == 0 else float(scored["usg_recall"])
        called = 0 if recall is None else round(recall * days)
        bars.append({"forecaster": name, "called": called, "recall": recall})
    return {"year": TEST_YEAR, "usg_aqi": USG_AQI, "bad_air_days": days, "bars": bars}


def _mean(values: list[float]) -> float | None:
    return float(np.mean(values)) if values else None


def live(scores: Sequence[dict[str, Any]], *, as_of: date) -> dict[str, Any]:
    """Chart 3's data: each scored day up to `as_of`, the city means and the day's MAE."""
    seen: set[str] = set()
    for s in scores:
        if s["forecast_date"] in seen:
            raise ReportableError(f"chart_live: {s['forecast_date']} scored twice")
        seen.add(s["forecast_date"])
    late = sum(date.fromisoformat(day) > as_of for day in seen)
    if late:
        raise ReportableError(f"chart_live: {late} days after {as_of.isoformat()}")
    days = []
    for s in sorted(scores, key=lambda s: str(s["forecast_date"])):
        monitors = s["monitors"]
        days.append(
            {
                "day": s["forecast_date"],
                "method": s["method"],
                "monitors": len(monitors),
                "forecast_mean": _mean([m["forecast_ug_m3"] for m in monitors]),
                "actual_mean": _mean([m["actual_ug_m3"] for m in monitors]),
                "mae": s["city"]["mae_ug_m3"],
            }
        )
    return {"as_of": as_of.isoformat(), "days": days}


def write(name: str, data: dict[str, Any], out_dir: Path = RESULTS_DIR) -> Path:
    """Write one of charts 2 to 4's data as `out_dir/name`."""
    if name not in WRITTEN:
        raise ReportableError(f"chart data: {name} is not one of charts 2 to 4")
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / name
    path.write_bytes((json.dumps(data, indent=2) + "\n").encode())
    return path

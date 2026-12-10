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

Until then each of charts 2 to 4 has a pending file (D-094): its real shape with every value null,
written by `python -m airwatch.evaluation.charts --pending` only where no file exists, so it
never overwrites a result. Every file written here fits `schemas/charts.schema.json`.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import date
from importlib import resources
from pathlib import Path
from typing import Any

import jsonschema
import numpy as np
import pandas as pd

from airwatch.errors import ReportableError
from airwatch.evaluation.guard import TestRead, require_key
from airwatch.observations.metadata import TEST_YEAR
from airwatch.training.cv import USG_AQI, score
from airwatch.training.run_models import MODELS

__all__ = [
    "CHARTS",
    "RESULTS_DIR",
    "WRITTEN",
    "bad_air",
    "check",
    "live",
    "months",
    "pending",
    "schema",
    "write",
    "write_pending",
]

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


def schema() -> dict[str, Any]:
    """Every chart file's schema, one `$defs` entry per declared file."""
    text = resources.files("airwatch.evaluation").joinpath("schemas/charts.schema.json")
    loaded: dict[str, Any] = json.loads(text.read_text(encoding="utf-8"))
    return loaded


def check(name: str, data: object) -> None:
    """Raise ReportableError naming where chart file `name`'s data leaves its schema."""
    if name not in CHARTS:
        raise ReportableError(f"{name} is not a declared chart")
    whole = schema()
    try:
        jsonschema.validate(data, {**whole, "$ref": f"#/$defs/{name}"})
    except jsonschema.ValidationError as exc:
        where = "/".join(str(part) for part in exc.absolute_path) or "the top level"
        raise ReportableError(f"{name}: schema refused at {where}") from None


def pending(name: str, headline: str) -> dict[str, Any]:
    """Chart file `name` before its result exists: its real shape, every value null (D-094)."""
    if name not in WRITTEN:
        raise ReportableError(f"chart data: {name} is not one of charts 2 to 4")
    if headline not in MODELS:
        raise ReportableError(f"chart data: {headline} is not a variant")
    if name == "chart_months.json":
        forecasters = [headline, "persistence"]
        return {
            "year": TEST_YEAR,
            "forecasters": forecasters,
            "months": [
                {"month": m, "rows": None, "mae": dict.fromkeys(forecasters)} for m in range(1, 13)
            ],
        }
    if name == "chart_bad_air.json":
        return {
            "year": TEST_YEAR,
            "usg_aqi": USG_AQI,
            "bad_air_days": None,
            "bars": [
                {"forecaster": f, "called": None, "recall": None} for f in (headline, *BASELINES)
            ],
        }
    return {"as_of": None, "days": []}


def write_pending(headline: str, out_dir: Path = RESULTS_DIR) -> list[Path]:
    """Write the pending file of each of charts 2 to 4 that has no file yet; keep the rest."""
    return [
        write(name, pending(name, headline), out_dir)
        for name in WRITTEN
        if not (out_dir / name).exists()
    ]


def write(name: str, data: dict[str, Any], out_dir: Path = RESULTS_DIR) -> Path:
    """Write one of charts 2 to 4's data as `out_dir/name`, once it fits the schema."""
    if name not in WRITTEN:
        raise ReportableError(f"chart data: {name} is not one of charts 2 to 4")
    check(name, data)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / name
    path.write_bytes((json.dumps(data, indent=2) + "\n").encode())
    return path


def main(argv: Sequence[str] | None = None) -> int:
    """`--pending`: write the missing pending files, for `results.json`'s headline model."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pending", action="store_true", required=True)
    parser.add_argument("--results-dir", type=Path, default=RESULTS_DIR)
    args = parser.parse_args(argv)
    try:
        results = json.loads((args.results_dir / "results.json").read_text(encoding="utf-8"))
        paths = write_pending(str(results["headline"]["model"]), args.results_dir)
    except ReportableError as exc:
        print(exc, file=sys.stderr)  # noqa: T201
        return 1
    print(f"wrote {len(paths)} pending chart files")  # noqa: T201
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

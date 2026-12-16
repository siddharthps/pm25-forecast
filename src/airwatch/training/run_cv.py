"""The baselines in cross-validation (#22, T16; D-008, D-009, D-065), on the real history.

Joins the feature table (T15, `data/features/`) to each target day's AQS label and CAMS daily
mean, both from the bucket, then scores:

- **the main table:** persistence and climatology on every exam row (a label and a D-1 mean);
- **the CAMS table:** all three on the exam rows that also have a CAMS mean (from 2022-08).

Reads only, and never a 2025 part: AQS parts for 2009-2024, CAMS parts for 2022-2024, both cut
at the period's end. CAMS's last day, 2024-12-31, runs past midnight UTC into the 2025 part, so
it has no CAMS mean. The report (counts and CV scores, no 2025 number) goes to `data/reports/cv/`.

    AWS_PROFILE=pm25 uv run python -m airwatch.training.run_cv
"""

from __future__ import annotations

import io
import json
import logging
import math
import time
from datetime import UTC, date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import boto3
import numpy as np
import pandas as pd

from airwatch.config import get_settings
from airwatch.evaluation.guard import TestRead, require_key
from airwatch.features.history import (
    DEV_LAST,
    DEV_YEARS,
    OUT_DIR,
    TABLE_NAME,
    MissingPartError,
)
from airwatch.logutil import configure
from airwatch.observations.sites import TRAINING_SITES
from airwatch.storage import S3Store
from airwatch.timeutil import local_day_window_utc
from airwatch.training.baselines import MAIN, WITH_CAMS
from airwatch.training.cv import cross_validate, exam_mask, fold_means
from airwatch.training.labels import labels
from airwatch.training.split import VALIDATION_YEARS, TestYearError, require_dev
from airwatch.validation.report import load_aqs_bulk
from airwatch.weather import cams as cams_source
from airwatch.weather.bulk import Part
from airwatch.weather.cams import HISTORY_START, CamsSource

if TYPE_CHECKING:
    from collections.abc import Sequence
    from zoneinfo import ZoneInfo

__all__ = [
    "CAMS_YEARS",
    "REPORT_DIR",
    "TestYearError",
    "load_cams",
    "load_labels",
    "render_markdown",
    "run",
    "to_json",
]

log = logging.getLogger(__name__)

CAMS_YEARS = range(HISTORY_START.year, DEV_LAST.year + 1)
REPORT_DIR = Path("data/reports/cv")


def load_labels(
    store: S3Store,
    tz: ZoneInfo,
    *,
    years: range = DEV_YEARS,
    last_day: date = DEV_LAST,
    key: TestRead | None = None,
) -> pd.DataFrame:
    """Each (monitor, day)'s label from the AQS parts for `years` (2009-2024 by default), cut at
    the end of `last_day`. A part or a day after 2024 needs T27's key (`labels`, D-091)."""
    require_key("load_labels", sum(y > DEV_LAST.year for y in years), key)
    pm, _ = load_aqs_bulk(store, years=years)
    pm = pm[pm["time_utc"] < local_day_window_utc(last_day, tz)[1]].reset_index(drop=True)
    return labels(pm, tz, key=key)


def load_cams(  # noqa: PLR0913  (the store, the monitors, the zone, and which parts and days)
    store: S3Store,
    sites: Sequence[str],
    tz: ZoneInfo,
    *,
    years: range = CAMS_YEARS,
    days: tuple[date, date] = (HISTORY_START, DEV_LAST),
    key: TestRead | None = None,
) -> pd.DataFrame:
    """Each (monitor, day)'s CAMS daily mean (all 24 hours) for `days`, from the history parts
    for `years` (2022-2024 by default), cut at the last day's end. A part or a day after 2024
    needs T27's key."""
    first_day, last_day = days
    require_key("load_cams", sum(y > DEV_LAST.year for y in years), key)
    require_key("load_cams", max((last_day - DEV_LAST).days, 0), key)
    frames = []
    for site in sites:
        for year in years:
            part = Part(CamsSource.HISTORY, site, year).key
            raw = store.get(part)
            if raw is None:
                raise MissingPartError(f"cams part missing: {part}")
            frames.append(pd.read_parquet(io.BytesIO(raw), engine="pyarrow"))
    rows = pd.concat(frames, ignore_index=True)
    rows = rows[rows["valid_utc"] < local_day_window_utc(last_day, tz)[1]]
    wanted = pd.date_range(first_day, last_day, freq="D").date
    means = cams_source.daily_means(rows, wanted, tz).rename(columns={"day": "target_day"})
    means = means[means["cams_mean"].notna()]
    return means[["site_id", "target_day", "cams_mean"]].reset_index(drop=True)


def _results(results: pd.DataFrame) -> dict[str, Any]:
    means = fold_means(results)
    return {
        "folds": results.to_dict("records"),
        "means": {str(k): v for k, v in means.to_dict("index").items()},
    }


def _clean(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _clean(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_clean(v) for v in value]
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, float | np.floating):
        return None if math.isnan(value) else float(value)
    return value


def to_json(summary: dict[str, Any]) -> str:
    """The summary as JSON, with blanks as null."""
    return json.dumps(_clean(summary), indent=1, allow_nan=False) + "\n"


def run(
    store: S3Store,
    sites: Sequence[str],
    tz: ZoneInfo,
    features: pd.DataFrame,
    *,
    report_dir: Path,
) -> dict[str, Any]:
    """Join, score both tables, save the report. Returns the summary."""
    require_dev(features["target_day"])
    table = features.merge(load_labels(store, tz), on=["site_id", "target_day"], how="left")
    table = table.merge(load_cams(store, sites, tz), on=["site_id", "target_day"], how="left")
    in_cv = pd.to_datetime(table["target_day"]).dt.year.isin(VALIDATION_YEARS)
    exam = exam_mask(table) & in_cv
    main = cross_validate(table, dict(MAIN))
    with_cams = cross_validate(table, dict(WITH_CAMS), require=("cams_mean",))
    summary = _clean(
        {
            "rows": {
                "table": len(table),
                "labelled": int(table["label"].notna().sum()),
                "exam": int(exam.sum()),
                "exam_with_cams": int((exam & table["cams_mean"].notna()).sum()),
            },
            "main": _results(main),
            "cams": _results(with_cams),
        }
    )
    report_dir.mkdir(parents=True, exist_ok=True)
    (report_dir / "baselines.json").write_text(to_json(summary), "utf-8")
    (report_dir / "baselines.md").write_text(render_markdown(summary), "utf-8")
    return dict(summary)


def _cell(value: Any) -> str:
    return "-" if value is None else f"{value:.3f}"


def _table(means: dict[str, dict[str, Any]]) -> list[str]:
    lines = [
        "| Forecast | Folds | Rows | MAE | RMSE | Skill | USG recall |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, m in means.items():
        lines.append(
            f"| {name} | {m['folds']} | {m['n']} | {_cell(m['mae'])} | {_cell(m['rmse'])} "
            f"| {_cell(m['skill'])} | {_cell(m['usg_recall'])} |"
        )
    return lines


def render_markdown(summary: dict[str, Any]) -> str:
    rows = summary["rows"]
    return "\n".join(
        [
            "# Baselines in cross-validation (2019-2024)",
            "",
            f"{rows['table']} rows; {rows['labelled']} with a label; {rows['exam']} exam rows "
            f"(label and D-1 mean); {rows['exam_with_cams']} also with a CAMS mean.",
            "",
            "## Main table",
            "",
            *_table(summary["main"]["means"]),
            "",
            "## CAMS table (rows with a CAMS mean)",
            "",
            *_table(summary["cams"]["means"]),
            "",
        ]
    )


def main() -> int:  # pragma: no cover  (pure wiring: a read-only report)
    configure()
    settings = get_settings()
    session = boto3.Session(profile_name=settings.aws_profile, region_name=settings.aws_region)
    store = S3Store(session.client("s3"), settings.data_bucket)
    started = time.perf_counter()
    features = pd.read_parquet(
        OUT_DIR / TABLE_NAME, columns=["site_id", "target_day", "pm_mean_d1"]
    )
    summary = run(store, TRAINING_SITES, settings.city_tz, features, report_dir=REPORT_DIR)
    log.info(
        "%d exam rows (%d with CAMS) in %.0f s at %s; report %s",
        summary["rows"]["exam"],
        summary["rows"]["exam_with_cams"],
        time.perf_counter() - started,
        datetime.now(UTC).isoformat(timespec="seconds"),
        REPORT_DIR / "baselines.md",
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

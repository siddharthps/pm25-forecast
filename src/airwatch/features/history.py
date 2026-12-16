"""The development-period feature table (#21, T15): 2009-2024 only (D-008), from the bucket.

Loads the AQS hourly history and ERA5 for the training monitors, builds one row per (monitor,
target day) with `build_features` (D-062), checks the table's shape, and saves it with a
counts-only report. Reads only: nothing is written to the bucket.

The 2025 test year is never read (D-008): only parts for 2009-2024 are fetched, and any row
after the last development day's local midnight is dropped. ERA5's parts are UTC years, so the
last local day, 2024-12-31, gets 17 of its 24 weather hours and its weather features are blank.

With `--weather gfs_archive` it builds T22's second table instead (D-077): the same AQS PM2.5
with the archived GFS forecasts as weather, for 2024-01-20 (the archive's first day) to
2024-12-31. The builder keeps only runs published before each issue time (D-051, D-062), so
only the weather columns can differ from the ERA5 table's.

    AWS_PROFILE=pm25 uv run python -m airwatch.features.history   # about 13 min
"""

from __future__ import annotations

import argparse
import io
import json
import logging
import time
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import boto3
import pandas as pd

from airwatch.config import get_settings
from airwatch.errors import ReportableError
from airwatch.evaluation.guard import TestRead, require_key
from airwatch.features.build import FEATURE_COLUMNS, KEY_COLUMNS, build_features
from airwatch.logutil import configure
from airwatch.observations.sites import TRAINING_SITES
from airwatch.storage import S3Store
from airwatch.timeutil import local_day_window_utc
from airwatch.validation.report import load_aqs_bulk
from airwatch.weather.bulk import ARCHIVE_START, Part
from airwatch.weather.openmeteo import Source

if TYPE_CHECKING:
    from zoneinfo import ZoneInfo

__all__ = [
    "DEV_FIRST",
    "DEV_LAST",
    "GFS_TABLE_NAME",
    "TABLE_NAME",
    "MissingPartError",
    "TableShapeError",
    "WeatherSourceError",
    "check_table",
    "dev_days",
    "dev_end_utc",
    "gfs_days",
    "load_inputs",
    "run",
    "summarise",
]

log = logging.getLogger(__name__)

DEV_FIRST = date(2009, 1, 1)
DEV_LAST = date(2024, 12, 31)
DEV_YEARS = range(DEV_FIRST.year, DEV_LAST.year + 1)
TABLE_NAME = f"dev-{DEV_FIRST.year}-{DEV_LAST.year}.parquet"
GFS_TABLE_NAME = f"gfs-{DEV_LAST.year}.parquet"
HISTORY_WEATHER = (Source.ERA5, Source.GFS_ARCHIVE)
REPORT_STEMS = {Source.ERA5: "features", Source.GFS_ARCHIVE: f"features-gfs-{DEV_LAST.year}"}
TABLE_NAMES = {Source.ERA5: TABLE_NAME, Source.GFS_ARCHIVE: GFS_TABLE_NAME}
OUT_DIR = Path("data/features")
REPORT_DIR = Path("data/reports/features")


class MissingPartError(ReportableError):
    """A weather part the development period needs is not in the bucket."""


class TableShapeError(ReportableError):
    """The feature table isn't one row per (monitor, target day) with D-062's columns."""


class WeatherSourceError(ReportableError):
    """A history table asked for weather other than ERA5 or the GFS archive."""


def dev_days() -> list[date]:
    """Every target day of the development period, in order."""
    n = (DEV_LAST - DEV_FIRST).days + 1
    return [DEV_FIRST + timedelta(days=i) for i in range(n)]


def gfs_days() -> list[date]:
    """Every target day of the GFS-archive table: the archive's first day to DEV_LAST."""
    n = (DEV_LAST - ARCHIVE_START).days + 1
    return [ARCHIVE_START + timedelta(days=i) for i in range(n)]


def dev_end_utc(tz: ZoneInfo) -> datetime:
    """The end of the last development day, local midnight, in UTC."""
    return local_day_window_utc(DEV_LAST, tz)[1]


def load_inputs(  # noqa: PLR0913  (the store, the monitors, the zone, which parts and days, the key)
    store: S3Store,
    sites: Sequence[str],
    tz: ZoneInfo,
    *,
    years: range = DEV_YEARS,
    weather: Source = Source.ERA5,
    last_day: date = DEV_LAST,
    key: TestRead | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """AQS hourly PM2.5 and `weather` (ERA5 or the GFS archive) for `sites` and `years`, cut at
    the end of `last_day`. A part or a day after the development period needs T27's key."""
    if weather not in HISTORY_WEATHER:
        raise WeatherSourceError(
            f"history weather must be era5 or gfs_archive, not {weather.value}"
        )
    require_key("load_inputs", sum(y > DEV_LAST.year for y in years), key)
    require_key("load_inputs", max((last_day - DEV_LAST).days, 0), key)
    end = local_day_window_utc(last_day, tz)[1]
    pm, _ = load_aqs_bulk(store, years=years)
    pm = pm[pm["time_utc"] < end].reset_index(drop=True)
    frames = []
    for site in sites:
        for year in years:
            part = Part(weather, site, year).key
            raw = store.get(part)
            if raw is None:
                raise MissingPartError(f"weather part missing: {part}")
            frames.append(pd.read_parquet(io.BytesIO(raw), engine="pyarrow"))
    wx = pd.concat(frames, ignore_index=True)
    wx = wx[wx["valid_utc"] <= end].reset_index(drop=True)
    return pm, wx


def check_table(
    table: pd.DataFrame,
    sites: Sequence[str],
    days: Sequence[date],
    *,
    period: tuple[date, date] = (DEV_FIRST, DEV_LAST),
) -> None:
    """Raise TableShapeError unless `table` has one row per site and day of `period` and D-062's
    columns."""
    if list(table.columns) != [*KEY_COLUMNS, *FEATURE_COLUMNS]:
        raise TableShapeError("columns differ from D-062's")
    dupes = int(table.duplicated(["site_id", "target_day"]).sum())
    if dupes:
        raise TableShapeError(f"{dupes} duplicate (monitor, target day) rows")
    expected = len(set(sites)) * len(set(days))
    if len(table) != expected:
        raise TableShapeError(
            f"{len(table)} rows, expected {expected} "
            f"({len(set(sites))} monitors x {len(set(days))} days)"
        )
    first, last = period
    outside = ~table["target_day"].between(first, last)
    if outside.any():
        raise TableShapeError(f"{int(outside.sum())} target days outside {first} to {last}")


def summarise(table: pd.DataFrame) -> dict[str, Any]:
    """Counts only: rows, complete rows, blanks per feature, PM blanks by monitor and year."""
    features = list(FEATURE_COLUMNS)
    blank = table[features].isna()
    years = pd.to_datetime(table["target_day"]).dt.year.astype(str)
    by_site_year = table["pm_mean_d1"].isna().groupby([table["site_id"], years]).sum().astype(int)
    grid = by_site_year.unstack(fill_value=0)
    nested = {
        str(site): {str(year): int(n) for year, n in row.items()} for site, row in grid.iterrows()
    }
    return {
        "rows": len(table),
        "monitors": int(table["site_id"].nunique()),
        "first_day": str(table["target_day"].min()),
        "last_day": str(table["target_day"].max()),
        "complete_rows": int((~blank.any(axis=1)).sum()),
        "blank_cells": {c: int(blank[c].sum()) for c in features},
        "pm_mean_d1_blank_by_monitor_year": nested,
    }


def render_markdown(summary: dict[str, Any]) -> str:
    lines = [
        "# Development-period feature table",
        "",
        f"{summary['rows']} rows: {summary['monitors']} monitors, "
        f"{summary['first_day']} to {summary['last_day']}. "
        f"{summary['complete_rows']} rows have every feature.",
        "",
        "| Feature | Blank rows |",
        "| --- | ---: |",
        *(f"| {c} | {n} |" for c, n in summary["blank_cells"].items()),
        "",
    ]
    return "\n".join(lines)


def run(  # noqa: PLR0913  (the store, the period, and where to write)
    store: S3Store,
    sites: Sequence[str],
    tz: ZoneInfo,
    days: Sequence[date],
    *,
    out_dir: Path,
    report_dir: Path,
    years: range = DEV_YEARS,
    weather: Source = Source.ERA5,
) -> dict[str, Any]:
    """Load, build, check, then save the table and its report. Returns the summary."""
    pm, wx = load_inputs(store, sites, tz, years=years, weather=weather)
    table = build_features(pm, wx, days, sites=sites, tz=tz)
    check_table(table, sites, days)
    out_dir.mkdir(parents=True, exist_ok=True)
    table.to_parquet(out_dir / TABLE_NAMES[weather], index=False)
    summary = summarise(table)
    report_dir.mkdir(parents=True, exist_ok=True)
    stem = REPORT_STEMS[weather]
    (report_dir / f"{stem}.json").write_text(json.dumps(summary, indent=1) + "\n", "utf-8")
    (report_dir / f"{stem}.md").write_text(render_markdown(summary), "utf-8")
    return summary


def main() -> int:  # pragma: no cover  (pure wiring: a one-off read-only run)
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--weather", choices=[s.value for s in HISTORY_WEATHER], default="era5")
    weather = Source(parser.parse_args().weather)
    days = dev_days() if weather is Source.ERA5 else gfs_days()
    years = DEV_YEARS if weather is Source.ERA5 else range(DEV_LAST.year, DEV_LAST.year + 1)
    configure()
    settings = get_settings()
    session = boto3.Session(profile_name=settings.aws_profile, region_name=settings.aws_region)
    store = S3Store(session.client("s3"), settings.data_bucket)
    started = time.perf_counter()
    summary = run(
        store,
        TRAINING_SITES,
        settings.city_tz,
        days,
        out_dir=OUT_DIR,
        report_dir=REPORT_DIR,
        years=years,
        weather=weather,
    )
    log.info(
        "%d rows (%d complete) in %.0f s at %s; table %s, report %s",
        summary["rows"],
        summary["complete_rows"],
        time.perf_counter() - started,
        datetime.now(UTC).isoformat(timespec="seconds"),
        OUT_DIR / TABLE_NAMES[weather],
        REPORT_DIR / f"{REPORT_STEMS[weather]}.md",
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

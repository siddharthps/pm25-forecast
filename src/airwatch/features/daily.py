"""Each target day's feature rows, kept once as built (#211, D-083).

The daily run builds the target day's rows at issue time with `build_features`, the training
code (D-062), and keeps them as `records/forecast_date=<target_day>/features.parquet` in the
private bucket, beside the day's forecast record (the pipeline's role may write there). A
day is written once: a later write reuses the stored rows, so a retry never changes what a past
window reads (D-075). Parquet keeps the builder's column types, so a stored row reads back
exactly.

`keep_day` is the daily run's step: refused before the issue time; a day already kept is reused
without fetching; otherwise AirNow's D-7 to D-1 (the issue day's last seven local days) and live
GFS for the target day, one site at a time, then the rows, kept unless it's a dry run.

The backfill rebuilds the days before the first kept one from AirNow's files fetched again and
the GFS archive. Re-fetched today, each AirNow file shows its final rewrite, last modified hours
after its hour, so `as_measured` counts its rows at the end of their hour (a stand-in, as AQS),
and those rows carry `backfilled = true`.
"""

from __future__ import annotations

import io
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Literal

import pandas as pd

from airwatch.errors import ReportableError
from airwatch.features.build import build_features
from airwatch.observations.schema import concat_hourly
from airwatch.timeutil import ensure_utc, issue_time_utc

if TYPE_CHECKING:
    from zoneinfo import ZoneInfo

    from airwatch.forecast.record import Store

__all__ = [
    "PM_DAYS",
    "ROWS_FILE",
    "ROWS_PREFIX",
    "DayOutcome",
    "TooEarlyForRowsError",
    "as_measured",
    "daily_rows",
    "decode_rows",
    "encode_rows",
    "keep_day",
    "keep_rows",
    "load_rows",
    "rows_key",
]

ROWS_PREFIX = "records/"
ROWS_FILE = "features.parquet"
HOUR = pd.Timedelta(hours=1)
PM_DAYS = 7

FetchDay = Callable[[date], tuple[pd.DataFrame, dict[str, int]]]
FetchWeather = Callable[[str, date], pd.DataFrame]
Status = Literal["dry_run", "kept", "already_kept"]


class TooEarlyForRowsError(ReportableError):
    """The day's rows were asked for before its issue time."""


@dataclass(frozen=True)
class DayOutcome:
    status: Status
    rows: pd.DataFrame


def rows_key(target: date) -> str:
    return f"{ROWS_PREFIX}forecast_date={target.isoformat()}/{ROWS_FILE}"


def daily_rows(  # noqa: PLR0913  (the inputs, the day, and how it was made)
    pm_hourly: pd.DataFrame,
    weather: pd.DataFrame,
    target: date,
    *,
    sites: Sequence[str],
    tz: ZoneInfo,
    backfilled: bool,
) -> pd.DataFrame:
    """The target day's rows, one per site, as known at its issue time."""
    rows = build_features(pm_hourly, weather, [target], sites=sites, tz=tz)
    return rows.assign(backfilled=backfilled)


def as_measured(pm_hourly: pd.DataFrame) -> pd.DataFrame:
    """AirNow rows fetched again, counted at the end of their hour (the backfill, D-083)."""
    return pm_hourly.assign(available_at_utc=pm_hourly["time_utc"] + HOUR)


def encode_rows(rows: pd.DataFrame) -> bytes:
    out = io.BytesIO()
    rows.to_parquet(out, index=False)
    return out.getvalue()


def decode_rows(data: bytes) -> pd.DataFrame:
    return pd.read_parquet(io.BytesIO(data))


def keep_rows(store: Store, target: date, rows: pd.DataFrame) -> tuple[bool, pd.DataFrame]:
    """Write `target`'s rows once; if they're already kept, return the stored ones."""
    days = set(rows["target_day"])
    if days != {target}:
        found = ", ".join(sorted(str(d) for d in days))
        raise ValueError(f"rows for {found} can't be kept as {target}")
    key = rows_key(target)
    if store.create_if_absent(key, encode_rows(rows)):
        return True, rows
    stored = store.get(key)
    if stored is None:
        raise RuntimeError(f"{key} exists but can't be read")
    return False, decode_rows(stored)


def load_rows(store: Store, target: date, *, days: int) -> pd.DataFrame:
    """The kept rows of the `days` target days ending with `target`; a missing day is skipped."""
    frames = []
    for back in range(days - 1, -1, -1):
        data = store.get(rows_key(target - timedelta(days=back)))
        if data is not None:
            frames.append(decode_rows(data))
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True)


def keep_day(  # noqa: PLR0913  (the day, each injected edge and the run's context)
    target: date,
    *,
    fetch_day: FetchDay,
    fetch_weather: FetchWeather,
    store: Store,
    sites: Sequence[str],
    tz: ZoneInfo,
    now: Callable[[], datetime],
    write: bool,
) -> DayOutcome:
    """Build the target day's rows at its issue time and keep them once (a dry run keeps none)."""
    issue_at = issue_time_utc(target)
    if ensure_utc(now()) < issue_at:
        raise TooEarlyForRowsError(f"{target}: issue time {issue_at.isoformat()} not reached")
    stored = store.get(rows_key(target))
    if stored is not None:
        return DayOutcome("already_kept", decode_rows(stored))
    issue_day = target - timedelta(days=1)
    pm = concat_hourly(fetch_day(issue_day - timedelta(days=k))[0] for k in range(PM_DAYS, 0, -1))
    weather = pd.concat([fetch_weather(site, target) for site in sites], ignore_index=True)
    rows = daily_rows(pm, weather, target, sites=sites, tz=tz, backfilled=False)
    if not write:
        return DayOutcome("dry_run", rows)
    created, kept = keep_rows(store, target, rows)
    return DayOutcome("kept" if created else "already_kept", kept)

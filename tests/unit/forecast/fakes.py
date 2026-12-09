"""Fakes for the daily job: an observed day of AirNow hours, CAMS as issued, S3 buckets."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from functools import cache
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from airwatch.features.build import FEATURE_COLUMNS, KEY_COLUMNS
from airwatch.features.daily import encode_rows, rows_key
from airwatch.observations.schema import POC_NOT_GIVEN, concat_hourly
from airwatch.timeutil import issue_time_utc, local_day_window_utc
from airwatch.weather import cams
from airwatch.weather.cams import CamsSource, issued_run_start
from airwatch.weather.leads import target_hours_utc
from airwatch.weather.openmeteo import COLUMNS, VARIABLES
from tests.unit.features.helpers import CALM
from tests.unit.validation.helpers import frame, varying

PHOENIX = ZoneInfo("America/Phoenix")
SITES = ("040130019", "040131003")
TARGET = date(2026, 11, 21)
ISSUE_AT = datetime(2026, 11, 20, 6, tzinfo=ZoneInfo("America/Chicago")).astimezone(UTC)
OBSERVED = date(2026, 11, 19)
PUBLISHED = ISSUE_AT - timedelta(hours=3)
PRIVATE, PUBLIC = "test-private-bucket", "test-public-bucket"


def observed_day(
    hours: dict[str, int] | None = None,
    *,
    base: dict[str, float] | None = None,
    available_at: datetime = PUBLISHED,
    day: date = OBSERVED,
) -> pd.DataFrame:
    """AirNow rows for `day`: `hours[site]` hours from local midnight (default 24 each)."""
    start = local_day_window_utc(day, PHOENIX)[0]
    frames = [
        frame(
            varying((hours or {}).get(site, 24), base=(base or {}).get(site, 8.0 + i)),
            site=site,
            poc=POC_NOT_GIVEN,
            method=None,
            source="airnow",
            start=start,
            available_at=available_at,
        )
        for i, site in enumerate(SITES)
    ]
    return concat_hourly(frames)


def fetcher(
    df: pd.DataFrame, drops: dict[str, int] | None = None, *, day: date = OBSERVED
) -> Callable[[date], tuple[pd.DataFrame, dict[str, int]]]:
    """A fetch_day that returns `df` for `day` (and refuses any other) and counts its calls."""

    def fetch_day(asked: date) -> tuple[pd.DataFrame, dict[str, int]]:
        assert asked == day, f"asked for {asked}, not {day}"
        fetch_day.calls += 1  # type: ignore[attr-defined]
        return df.copy(), dict(drops or {})

    fetch_day.calls = 0  # type: ignore[attr-defined]
    return fetch_day


class CamsFetcher:
    """A live CAMS fetch: the target's as-issued run, published 9 h 48 min after it started.

    Every hour holds `value`. `fail` raises like an unreachable Open-Meteo. Calls are counted.
    """

    def __init__(self, *, value: float = 6.0, fail: bool = False) -> None:
        self.value, self.fail = value, fail
        self.calls: list[tuple[str, date]] = []

    def __call__(self, site: str, target: date) -> pd.DataFrame:
        self.calls.append((site, target))
        if self.fail:
            raise ConnectionError("Open-Meteo unreachable")
        start, end = local_day_window_utc(target, PHOENIX)
        first = datetime.combine(start.date(), datetime.min.time(), tzinfo=UTC)
        hours = (end.date() - start.date()).days * 24 + 24
        run = issued_run_start(target)
        return pd.DataFrame(
            {
                "site_id": site,
                "valid_utc": pd.to_datetime(
                    [first + timedelta(hours=h) for h in range(hours)], utc=True
                ),
                cams.VARIABLE: self.value,
                "source": CamsSource.LIVE.value,
                "run_start_utc": pd.Timestamp(run),
                "available_at_utc": pd.Timestamp(run + timedelta(hours=9, minutes=48)),
            },
            columns=list(cams.COLUMNS),
        )


class HistoryFetcher:
    """AirNow for any local day: 24 hours a site, each published an hour after it. Counts days."""

    def __init__(self, value: float = 8.0) -> None:
        self.value = value
        self.days: list[date] = []

    def __call__(self, day: date) -> tuple[pd.DataFrame, dict[str, int]]:
        self.days.append(day)
        after = local_day_window_utc(day, PHOENIX)[1] + timedelta(hours=1)
        rows = observed_day(base=dict.fromkeys(SITES, self.value), day=day, available_at=after)
        return rows.assign(available_at_utc=rows["time_utc"] + pd.Timedelta(hours=1)), {}


class GfsFetcher:
    """Live GFS for the target day, every variable calm, from a run published before the issue
    time. `fail` raises like an unreachable Open-Meteo. Calls are counted."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[tuple[str, date]] = []

    def __call__(self, site: str, target: date) -> pd.DataFrame:
        self.calls.append((site, target))
        if self.fail:
            raise ConnectionError("Open-Meteo unreachable")
        stamps = target_hours_utc(target, PHOENIX)
        run = datetime.combine(target - timedelta(days=1), datetime.min.time(), tzinfo=UTC)
        cols: dict[str, object] = {"site_id": site, "valid_utc": pd.to_datetime(stamps, utc=True)}
        for var in VARIABLES:
            cols[var] = [CALM[var]] * len(stamps)
        cols["source"] = "gfs_live"
        cols["run_start_utc"] = pd.Timestamp(run)
        cols["available_at_utc"] = pd.Timestamp(run + timedelta(hours=4))
        return pd.DataFrame(cols, columns=list(COLUMNS)).astype(
            {"site_id": "string", "source": "string"}
        )


def object_versions(s3: Any, bucket: str, key: str) -> int:
    """How many versions of exactly `key` exist (the bucket is versioned)."""
    found = s3.list_object_versions(Bucket=bucket, Prefix=key).get("Versions", [])
    return sum(1 for v in found if v["Key"] == key)


class MemoryStore:
    """An in-memory bucket for runs that never touch S3 (dry runs, properties)."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def get(self, key: str) -> bytes | None:
        return self.objects.get(key)

    def put(self, key: str, data: bytes) -> None:
        self.objects[key] = data

    def list_keys(self, prefix: str) -> list[str]:
        return sorted(k for k in self.objects if k.startswith(prefix))

    def create_if_absent(self, key: str, data: bytes) -> bool:
        if key in self.objects:
            return False
        self.objects[key] = data
        return True


def feature_rows(
    days: list[date], sites: tuple[str, ...] = SITES, *, pm: float = 10.0
) -> pd.DataFrame:
    """Kept feature rows (D-083's columns) for `days` and `sites`: every numeric feature 1.0,
    `pm_mean_d1` = `pm` plus the day's offset from the first day, so each day reads apart."""
    records = []
    for day in days:
        for site in sites:
            row: dict[str, object] = dict.fromkeys(FEATURE_COLUMNS, 1.0)
            row |= {
                "site_id": site,
                "target_day": day,
                "issue_at_utc": pd.Timestamp(issue_time_utc(day)),
                "monitor": site,
                "pm_mean_d1": pm + (day - days[0]).days,
                "pm_hours_d1": 24,
                "day_of_week": day.weekday(),
                "fireworks_day": 0,
            }
            records.append(row)
    out = pd.DataFrame(records, columns=[*KEY_COLUMNS, *FEATURE_COLUMNS])
    out["site_id"] = out["site_id"].astype("string")
    out["monitor"] = pd.Categorical(out["monitor"], categories=sorted(sites))
    return out.assign(backfilled=False)


@cache
def kept_day(day: date, sites: tuple[str, ...] = SITES, *, pm: float = 10.0) -> bytes:
    """`feature_rows` for one day as a kept file's bytes, encoded once per test process."""
    return encode_rows(feature_rows([day], sites, pm=pm))


def keep_days(
    store: MemoryStore, days: list[date], sites: tuple[str, ...] = SITES, *, pm: float = 10.0
) -> None:
    """Put each day's kept rows (`kept_day`) in `store`, as `keep_rows` would."""
    for day in days:
        store.put(rows_key(day), kept_day(day, sites, pm=pm))


class FakeServed:
    """A served model without torch: each row's forecast is the mean `pm_mean_d1` of its
    monitor's window days found in the inputs. Records the latest input day it was given."""

    def __init__(self, *, model: str = "TCN", window: int = 3, bad: bool = False) -> None:
        self._model, self._setting, self.bad = model, {"window": window, "channels": 4}, bad
        self.latest_input_day: date | None = None

    @property
    def model(self) -> str:
        return self._model

    @property
    def setting(self) -> dict[str, int]:
        return self._setting

    def forecast(self, inputs: pd.DataFrame, rows: pd.DataFrame) -> np.ndarray:
        days = pd.to_datetime(inputs["target_day"]).dt.date
        self.latest_input_day = max(days) if len(days) else None
        out = []
        for monitor, day in zip(rows["monitor"].astype(str), rows["target_day"], strict=True):
            first = day - timedelta(days=self._setting["window"] - 1)
            mine = inputs[(inputs["monitor"].astype(str) == monitor) & days.between(first, day)]
            out.append(float(mine["pm_mean_d1"].mean()))
        values = np.asarray(out, dtype=float)
        return values * np.nan if self.bad else values

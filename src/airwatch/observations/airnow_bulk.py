"""AirNow history download (#28, T22; D-004, D-077): one Parquet file per local month in S3.

The AirNow side of the AirNow-vs-AQS gap: every local day from AirNow's first hourly file
(2019-05-28) to the development period's last day (2024-12-31), at the training monitors. A
day outside that period is refused before anything is fetched, so no 2025 local day is read
(D-008). The last local day's hours run into 2025-01-01 UTC; they belong to 2024-12-31.

- **Durable record:** a manifest in S3 (`MANIFEST_KEY`) lists every finished month, with its
  rows, days, each day's drops by reason (a missing file included), sha256 and fetch time.
  "Done" comes from the manifest, never from local files.
- **Order of writes:** the data file first, then its manifest entry. A crash in between leaves
  an unrecorded file, which the next run fetches again and overwrites (same key).
- **Resumable and idempotent:** a rerun fetches only months missing from the manifest. Every
  month is in the past, so a recorded month is final.
- **Paced:** `Pacer` keeps a minimum gap between file requests (the script hooks it into the
  HTTP client); retries live in `metadata.fetch_response`.
- **Quiet:** logs say which month and how many rows, never a measurement or a URL.
- **Single writer:** one run at a time (the manifest is read, updated and written back).
"""

from __future__ import annotations

import calendar
import hashlib
import io
import json
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Protocol

import pandas as pd

from airwatch.errors import ReportableError
from airwatch.observations.schema import concat_hourly, validate_hourly

__all__ = [
    "FIRST_DAY",
    "LAST_DAY",
    "MANIFEST_KEY",
    "PREFIX",
    "Bucket",
    "FetchDay",
    "MonthPart",
    "OutsidePeriodError",
    "Pacer",
    "Summary",
    "load_manifest",
    "plan_parts",
    "run_download",
]

log = logging.getLogger(__name__)

FIRST_DAY = date(2019, 5, 28)
LAST_DAY = date(2024, 12, 31)
PREFIX = "raw/airnow/hourly/"
MANIFEST_KEY = PREFIX + "manifest.json"

FetchDay = Callable[[date], tuple[pd.DataFrame, Mapping[str, int]]]


class Bucket(Protocol):
    """What the download needs from a bucket (airwatch.storage.S3Store, or a test fake)."""

    def get(self, key: str) -> bytes | None: ...
    def put(self, key: str, data: bytes) -> None: ...


class OutsidePeriodError(ReportableError):
    """A requested day lies outside AirNow's history inside the development period."""


@dataclass(frozen=True, order=True)
class MonthPart:
    """One local calendar month of AirNow hours at the training monitors."""

    year: int
    month: int

    @property
    def key(self) -> str:
        return f"{PREFIX}month={self.year:04d}-{self.month:02d}.parquet"

    def days(self, first_day: date, last_day: date) -> list[date]:
        """The month's days inside [`first_day`, `last_day`]."""
        n = calendar.monthrange(self.year, self.month)[1]
        every = (date(self.year, self.month, d) for d in range(1, n + 1))
        return [d for d in every if first_day <= d <= last_day]


@dataclass(frozen=True)
class Summary:
    fetched_parts: int
    rows: int


class Pacer:
    """Waits so that successive calls are at least `interval_s` apart; the first never waits."""

    def __init__(
        self,
        interval_s: float,
        *,
        monotonic: Callable[[], float],
        sleep: Callable[[float], None],
    ) -> None:
        self.interval_s = interval_s
        self._monotonic, self._sleep = monotonic, sleep
        self._last: float | None = None

    def __call__(self) -> None:
        if self._last is not None:
            wait = self._last + self.interval_s - self._monotonic()
            if wait > 0:
                self._sleep(wait)
        self._last = self._monotonic()


def _require_period(first_day: date, last_day: date) -> None:
    if first_day > last_day:
        raise OutsidePeriodError(f"first day {first_day} is after last day {last_day}: outside")
    if first_day < FIRST_DAY or last_day > LAST_DAY:
        raise OutsidePeriodError(
            f"{first_day} to {last_day} is outside {FIRST_DAY} to {LAST_DAY} (D-077, D-008)"
        )


def plan_parts(
    *, first_day: date, last_day: date, manifest_parts: Mapping[str, Any]
) -> list[MonthPart]:
    """Months touching [`first_day`, `last_day`] that the manifest doesn't record yet."""
    _require_period(first_day, last_day)
    parts: list[MonthPart] = []
    year, month = first_day.year, first_day.month
    while (year, month) <= (last_day.year, last_day.month):
        part = MonthPart(year, month)
        if part.key not in manifest_parts:
            parts.append(part)
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)  # noqa: PLR2004
    return parts


def load_manifest(store: Bucket) -> dict[str, Any]:
    raw = store.get(MANIFEST_KEY)
    if raw is None:
        return {"version": 1, "parts": {}}
    manifest: dict[str, Any] = json.loads(raw)
    return manifest


def _parquet_bytes(df: pd.DataFrame) -> bytes:
    buf = io.BytesIO()
    df.to_parquet(buf, index=False, engine="pyarrow")
    return buf.getvalue()


def run_download(
    store: Bucket,
    fetch_day: FetchDay,
    *,
    first_day: date,
    last_day: date,
    now: Callable[[], datetime],
) -> Summary:
    """Fetch every unrecorded month in the period, writing data before its manifest entry."""
    manifest = load_manifest(store)
    parts = plan_parts(first_day=first_day, last_day=last_day, manifest_parts=manifest["parts"])
    log.info("%d month(s) to fetch", len(parts))
    total = 0
    for i, part in enumerate(parts, start=1):
        frames: list[pd.DataFrame] = []
        drops: dict[str, dict[str, int]] = {}
        month_days = part.days(first_day, last_day)
        for day in month_days:
            hourly, day_drops = fetch_day(day)
            frames.append(hourly)
            drops[day.isoformat()] = {k: int(v) for k, v in sorted(day_drops.items())}
        df = concat_hourly(frames)
        validate_hourly(df)
        fetched = now()
        if fetched.utcoffset() != timedelta(0):
            raise ValueError("fetch time must be UTC")
        data = _parquet_bytes(df)
        store.put(part.key, data)
        manifest["parts"][part.key] = {
            "key": part.key,
            "year": part.year,
            "month": part.month,
            "days": len(month_days),
            "rows": len(df),
            "drops": drops,
            "sha256": hashlib.sha256(data).hexdigest(),
            "fetched_at_utc": fetched.isoformat(),
        }
        store.put(MANIFEST_KEY, json.dumps(manifest, indent=1, sort_keys=True).encode("utf-8"))
        total += len(df)
        log.info(
            "[%d/%d] %04d-%02d: %d days, %d rows",
            i,
            len(parts),
            part.year,
            part.month,
            len(month_days),
            len(df),
        )
    return Summary(fetched_parts=len(parts), rows=total)

"""The backfill: the 28 target days before the first daily-kept one (#211, D-083).

It finds the first day the daily job kept (not one it filled itself), fetches each AirNow local
day once and counts it by measurement time, takes the GFS archive for the span, and builds each
day through `daily_rows`, flagged as backfilled. A dry run writes nothing but counts the days
already kept and those `--apply` would keep (#216); a second run keeps nothing new.
"""

from __future__ import annotations

from datetime import date, timedelta
from functools import cache

import pandas as pd
import pytest

from airwatch.features import backfill, daily
from tests.unit.features.helpers import PHOENIX, SITES, pm_history, weather_day
from tests.unit.features.test_daily import _level
from tests.unit.forecast.fakes import MemoryStore

FIRST = date(2026, 1, 15)
SPAN = [FIRST - timedelta(days=k) for k in range(backfill.BACKFILL_DAYS, 0, -1)]


@cache
def _frames() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Built once per worker (#222: about 0.85 s a test); each test gets its own copies."""
    pm = pm_history(FIRST, _level, source="airnow", days_back=40)
    pm["available_at_utc"] = pm["time_utc"] + pd.Timedelta(days=400)
    weather = pd.concat(
        [weather_day(d, site=s, source="gfs_archive") for d in SPAN for s in SITES],
        ignore_index=True,
    )
    return pm, weather


class Sources:
    """AirNow re-fetched today (published long after) and the GFS archive, recording calls."""

    def __init__(self) -> None:
        pm, weather = _frames()
        self.pm = pm.copy()
        self.weather = weather.copy()
        self.days: list[date] = []
        self.archive: list[tuple[str, date, date]] = []

    def day(self, d: date) -> tuple[pd.DataFrame, dict[str, int]]:
        self.days.append(d)
        start, end = daily_window(d)
        return self.pm[(self.pm["time_utc"] >= start) & (self.pm["time_utc"] < end)], {}

    def gfs(self, site: str, start: date, end: date) -> pd.DataFrame:
        self.archive.append((site, start, end))
        return self.weather[self.weather["site_id"] == site]


def daily_window(d: date) -> tuple[pd.Timestamp, pd.Timestamp]:
    from airwatch.timeutil import local_day_window_utc  # noqa: PLC0415

    start, end = local_day_window_utc(d, PHOENIX)
    return pd.Timestamp(start), pd.Timestamp(end)


def kept_daily(store: MemoryStore, target: date) -> None:
    rows = pd.DataFrame({"target_day": [target], "backfilled": [False]})
    store.objects[daily.rows_key(target)] = daily.encode_rows(rows)


class ReadOnlyStore(MemoryStore):
    """A bucket a dry run may only read: any write fails the test at the call."""

    def put(self, key: str, data: bytes) -> None:
        raise AssertionError(f"a dry run wrote {len(data)} bytes to {key}")

    def create_if_absent(self, key: str, data: bytes) -> bool:
        raise AssertionError(f"a dry run wrote {len(data)} bytes to {key}")


def kept_backfilled(store: MemoryStore, target: date) -> None:
    rows = pd.DataFrame({"target_day": [target], "backfilled": [True]})
    store.objects[daily.rows_key(target)] = daily.encode_rows(rows)


def run(store: MemoryStore, sources: Sources, *, apply: bool) -> backfill.Outcome:
    return backfill.backfill(
        fetch_day=sources.day,
        fetch_archive=sources.gfs,
        store=store,
        sites=SITES,
        tz=PHOENIX,
        apply=apply,
    )


def test_it_waits_for_the_first_daily_kept_day() -> None:
    with pytest.raises(
        backfill.BackfillError,
        match=r"^no_daily_rows: no features\.parquet under records/ from the daily job$",
    ):
        run(MemoryStore(), Sources(), apply=False)


def test_the_records_beside_the_rows_are_never_taken_for_a_kept_day() -> None:
    store = MemoryStore()
    for d in (FIRST - timedelta(days=40), FIRST - timedelta(days=1)):
        store.objects[f"records/forecast_date={d.isoformat()}/forecast.json"] = b"{}"
        store.objects[f"records/forecast_date={d.isoformat()}/cams.json"] = b"{}"
    kept_daily(store, FIRST)
    assert backfill.first_daily_day(store) == FIRST


def test_a_dry_run_builds_the_28_days_before_and_writes_nothing() -> None:
    store, sources = MemoryStore(), Sources()
    kept_daily(store, FIRST)
    before = dict(store.objects)
    out = run(store, sources, apply=False)
    assert backfill.BACKFILL_DAYS == 28
    assert (out.first_daily, out.days, out.kept, out.already) == (FIRST, SPAN, 28, 0)
    assert out.rows == backfill.BACKFILL_DAYS * len(SITES)
    assert store.objects == before


def test_a_dry_run_counts_the_days_already_kept_and_those_it_would_keep() -> None:
    store, sources = ReadOnlyStore(), Sources()
    kept_daily(store, FIRST)
    for target in (SPAN[0], SPAN[1], SPAN[13], SPAN[26], SPAN[27]):
        kept_backfilled(store, target)
    before = dict(store.objects)
    out = run(store, sources, apply=False)
    assert (out.first_daily, out.kept, out.already) == (FIRST, 23, 5)
    assert out.rows == backfill.BACKFILL_DAYS * len(SITES)
    assert store.objects == before


def test_after_an_apply_a_dry_run_finds_every_day_kept() -> None:
    store = MemoryStore()
    kept_daily(store, FIRST)
    run(store, Sources(), apply=True)
    out = run(store, Sources(), apply=False)
    assert (out.kept, out.already) == (0, backfill.BACKFILL_DAYS)


@pytest.mark.parametrize(
    ("apply", "expected"),
    [
        (
            False,
            "backfill 2025-12-18 to 2026-01-14 before 2026-01-15: 280 rows built, "
            "23 days to keep, 5 already kept (dry run, nothing written)",
        ),
        (
            True,
            "backfill 2025-12-18 to 2026-01-14 before 2026-01-15: 280 rows built, "
            "23 days kept, 5 already kept",
        ),
    ],
    ids=["dry-run", "apply"],
)
def test_the_summary_says_what_a_run_did_or_would_do(apply: bool, expected: str) -> None:
    out = backfill.Outcome(FIRST, SPAN, kept=23, already=5, rows=280)
    assert backfill.summary(out, apply=apply) == expected


def test_each_airnow_day_is_fetched_once_and_the_archive_once_a_site() -> None:
    store, sources = MemoryStore(), Sources()
    kept_daily(store, FIRST)
    run(store, sources, apply=False)
    first_pm = SPAN[0] - timedelta(days=1 + daily.PM_DAYS)
    last_pm = FIRST - timedelta(days=3)
    expected = [first_pm + timedelta(days=k) for k in range((last_pm - first_pm).days + 1)]
    assert sources.days == expected
    assert sources.archive == [(s, SPAN[0], FIRST) for s in SITES]


def test_applied_it_keeps_each_day_as_daily_rows_flagged_then_nothing_twice() -> None:
    store, sources = MemoryStore(), Sources()
    kept_daily(store, FIRST)
    out = run(store, sources, apply=True)
    assert (out.kept, out.already) == (backfill.BACKFILL_DAYS, 0)
    stand_in = daily.as_measured(sources.pm)
    for target in SPAN:
        stored = daily.decode_rows(store.objects[daily.rows_key(target)])
        expected = daily.daily_rows(
            stand_in, sources.weather, target, sites=SITES, tz=PHOENIX, backfilled=True
        )
        pd.testing.assert_frame_equal(stored, expected)
    again = run(store, Sources(), apply=True)
    assert (again.first_daily, again.kept, again.already) == (FIRST, 0, backfill.BACKFILL_DAYS)

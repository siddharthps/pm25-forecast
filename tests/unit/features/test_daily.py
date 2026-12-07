"""Each day's feature rows, kept once, and the backfill's stand-in PM2.5 (#211, D-083).

A day's rows are `build_features`' rows with a `backfilled` flag, stored as Parquet that reads
back exactly. A day is written once: a second write reuses the stored rows. The backfill's
re-fetched AirNow files count by measurement time, so a day rebuilt from them equals the day the
live run built from the same values published on time.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pandas as pd
import pytest

from airwatch.features import daily
from airwatch.features.build import build_features
from airwatch.timeutil import local_day_window_utc
from tests.unit.features.helpers import (
    ISSUE_AT,
    PHOENIX,
    SITES,
    TARGET,
    pm_history,
    weather_day,
)
from tests.unit.forecast.fakes import MemoryStore


def _level(site: str, d: date) -> float:
    return 5.0 + (d.toordinal() + int(site[-2:])) % 11


def inputs(target: date = TARGET) -> tuple[pd.DataFrame, pd.DataFrame]:
    pm = pm_history(target, _level, source="airnow")
    weather = pd.concat([weather_day(target, site=s, source="gfs_archive") for s in SITES])
    return pm, weather


def rows_for(target: date = TARGET, *, backfilled: bool = False) -> pd.DataFrame:
    pm, weather = inputs(target)
    return daily.daily_rows(pm, weather, target, sites=SITES, tz=PHOENIX, backfilled=backfilled)


def test_the_key_is_the_target_day_under_features_daily() -> None:
    assert daily.rows_key(date(2026, 12, 7)) == "records/forecast_date=2026-12-07/features.parquet"


def test_a_days_rows_are_build_features_rows_with_the_flag() -> None:
    pm, weather = inputs()
    built = build_features(pm, weather, [TARGET], sites=SITES, tz=PHOENIX)
    rows = rows_for(backfilled=True)
    pd.testing.assert_frame_equal(rows.drop(columns="backfilled"), built)
    assert rows["backfilled"].tolist() == [True] * len(SITES)
    assert not rows_for()["backfilled"].any()


def test_rows_read_back_exactly() -> None:
    rows = rows_for()
    pd.testing.assert_frame_equal(daily.decode_rows(daily.encode_rows(rows)), rows)


def test_a_day_is_written_once_and_then_reused() -> None:
    store = MemoryStore()
    first = rows_for()
    assert daily.keep_rows(store, TARGET, first) == (True, first)
    other = first.assign(pm_mean_d1=first["pm_mean_d1"] + 1.0)
    created, kept = daily.keep_rows(store, TARGET, other)
    assert not created
    pd.testing.assert_frame_equal(kept, first)
    assert list(store.objects) == [daily.rows_key(TARGET)]


def test_rows_for_another_day_are_refused() -> None:
    with pytest.raises(ValueError, match=r"^rows for 2026-01-15 can't be kept as 2026-01-16$"):
        daily.keep_rows(MemoryStore(), TARGET + timedelta(days=1), rows_for())


def test_the_backfill_counts_re_fetched_hours_by_measurement_time() -> None:
    """Re-fetched today, every file looks published long after the issue time; counted at the
    end of its hour, the day equals the one built from the same values published on time."""
    pm, weather = inputs()
    late = pm.assign(available_at_utc=pm["time_utc"] + pd.Timedelta(days=300))
    stand_in = daily.as_measured(late)
    pd.testing.assert_series_equal(
        stand_in["available_at_utc"], pm["time_utc"] + pd.Timedelta(hours=1), check_names=False
    )
    unread = daily.daily_rows(late, weather, TARGET, sites=SITES, tz=PHOENIX, backfilled=True)
    assert unread["pm_mean_d1"].isna().all()
    rebuilt = daily.daily_rows(stand_in, weather, TARGET, sites=SITES, tz=PHOENIX, backfilled=True)
    pd.testing.assert_frame_equal(
        rebuilt.drop(columns="backfilled"), rows_for().drop(columns="backfilled")
    )


def test_the_window_reads_the_kept_days_it_finds() -> None:
    store = MemoryStore()
    days = [TARGET - timedelta(days=k) for k in (0, 1, 3)]
    for d in days:
        daily.keep_rows(store, d, rows_for(d))
    window = daily.load_rows(store, TARGET, days=3)
    assert sorted(window["target_day"].unique()) == sorted(
        d for d in days if d > TARGET - timedelta(days=3)
    )


class Fetches:
    """Fake AirNow days and live-GFS sites, built from `inputs()`, recording every call."""

    def __init__(self, target: date = TARGET) -> None:
        self.pm, self.weather = inputs(target)
        self.days: list[date] = []
        self.sites: list[tuple[str, date]] = []

    def day(self, d: date) -> tuple[pd.DataFrame, dict[str, int]]:
        self.days.append(d)
        start, end = local_day_window_utc(d, PHOENIX)
        hours = self.pm[(self.pm["time_utc"] >= start) & (self.pm["time_utc"] < end)]
        return hours.reset_index(drop=True), {}

    def site(self, site: str, target: date) -> pd.DataFrame:
        self.sites.append((site, target))
        mine = self.weather[self.weather["site_id"] == site]
        return mine.assign(source="gfs_live").reset_index(drop=True)


def keep(
    store: MemoryStore, fetches: Fetches, *, write: bool, at: datetime = ISSUE_AT
) -> daily.DayOutcome:
    return daily.keep_day(
        TARGET,
        fetch_day=fetches.day,
        fetch_weather=fetches.site,
        store=store,
        sites=SITES,
        tz=PHOENIX,
        now=lambda: at,
        write=write,
    )


def test_a_dry_run_builds_the_day_from_d7_to_d1_and_live_gfs_and_writes_nothing() -> None:
    store, fetches = MemoryStore(), Fetches()
    out = keep(store, fetches, write=False)
    assert out.status == "dry_run"
    issue_day = TARGET - timedelta(days=1)
    assert fetches.days == [issue_day - timedelta(days=k) for k in range(7, 0, -1)]
    assert fetches.sites == [(s, TARGET) for s in SITES]
    expected = daily.daily_rows(
        fetches.pm,
        fetches.weather.assign(source="gfs_live"),
        TARGET,
        sites=SITES,
        tz=PHOENIX,
        backfilled=False,
    )
    pd.testing.assert_frame_equal(out.rows, expected)
    assert store.objects == {}


def test_a_written_day_is_kept_once_and_a_rerun_fetches_nothing() -> None:
    store = MemoryStore()
    first = keep(store, Fetches(), write=True)
    assert first.status == "kept"
    again_fetches = Fetches()
    again = keep(store, again_fetches, write=True)
    assert again.status == "already_kept"
    assert (again_fetches.days, again_fetches.sites) == ([], [])
    pd.testing.assert_frame_equal(again.rows, first.rows)


def test_a_run_before_the_issue_time_is_refused_before_any_fetch() -> None:
    fetches = Fetches()
    with pytest.raises(
        daily.TooEarlyForRowsError, match=r"^2026-01-15: issue time .* not reached$"
    ):
        keep(MemoryStore(), fetches, write=True, at=ISSUE_AT - timedelta(seconds=1))
    assert (fetches.days, fetches.sites) == ([], [])


def test_a_kept_file_holds_no_pandas_index() -> None:
    rows = rows_for().iloc[::-1]
    back = daily.decode_rows(daily.encode_rows(rows))
    pd.testing.assert_index_equal(back.index, pd.RangeIndex(len(rows)))
    pd.testing.assert_frame_equal(back, rows.reset_index(drop=True))


def test_rows_for_several_days_are_refused_naming_each() -> None:
    both = pd.concat([rows_for(TARGET - timedelta(days=1)), rows_for()], ignore_index=True)
    with pytest.raises(
        ValueError, match=r"^rows for 2026-01-14, 2026-01-15 can't be kept as 2026-01-15$"
    ):
        daily.keep_rows(MemoryStore(), TARGET, both)


class GoneStore(MemoryStore):
    """A key that exists but reads as missing (deleted between the two calls)."""

    def create_if_absent(self, key: str, data: bytes) -> bool:
        del key, data
        return False


def test_a_kept_day_that_cant_be_read_is_an_error_naming_its_key() -> None:
    with pytest.raises(
        RuntimeError,
        match=r"^records/forecast_date=2026-01-15/features\.parquet exists but can't be read$",
    ):
        daily.keep_rows(GoneStore(), TARGET, rows_for())


class RacingStore(MemoryStore):
    """Another run keeps the day between this run's check and its write."""

    def __init__(self, rival: pd.DataFrame) -> None:
        super().__init__()
        self.rival = rival

    def create_if_absent(self, key: str, data: bytes) -> bool:
        self.objects.setdefault(key, daily.encode_rows(self.rival))
        return super().create_if_absent(key, data)


def test_a_run_that_loses_the_race_returns_the_winners_rows() -> None:
    rival = rows_for().assign(pm_mean_d1=99.0)
    out = keep(RacingStore(rival), Fetches(), write=True)
    assert out.status == "already_kept"
    pd.testing.assert_frame_equal(out.rows, rival)


def test_the_window_is_exactly_its_days_in_order() -> None:
    store = MemoryStore()
    for k in range(-1, 4):
        d = TARGET - timedelta(days=k)
        daily.keep_rows(store, d, rows_for(d))
    window = daily.load_rows(store, TARGET, days=3)
    expected = [TARGET - timedelta(days=k) for k in (2, 2, 1, 1, 0, 0)]
    assert window["target_day"].tolist() == expected
    pd.testing.assert_index_equal(window.index, pd.RangeIndex(len(expected)))


def test_an_empty_window_is_an_empty_frame() -> None:
    assert daily.load_rows(MemoryStore(), TARGET, days=3).empty

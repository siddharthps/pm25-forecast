"""The AirNow history download (#28, T22; D-004, D-077): monthly parts, manifest, resumable."""

from __future__ import annotations

import hashlib
import io
import json
import logging
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pandas as pd
import pytest

from airwatch.errors import ReportableError
from airwatch.observations.airnow import fetch_local_day
from airwatch.observations.airnow_bulk import (
    FIRST_DAY,
    LAST_DAY,
    MANIFEST_KEY,
    PREFIX,
    MonthPart,
    OutsidePeriodError,
    Pacer,
    load_manifest,
    plan_parts,
    run_download,
)
from airwatch.observations.schema import HOURLY_COLUMNS, validate_hourly
from airwatch.training.split import DEV_LAST
from tests.unit.forecast.fakes import MemoryStore
from tests.unit.observations.airnow_fakes import day_transport

PHOENIX = ZoneInfo("America/Phoenix")
CHICAGO = ZoneInfo("America/Chicago")
SITES = ("040130019", "040131003")
NOW = datetime(2026, 12, 4, 19, 0, tzinfo=UTC)
SECRET_VALUE = 987.6


def fake_day(site_ids: tuple[str, ...] = SITES, value: float = 8.0):
    """A fetch_day stand-in: 24 hours per site for the local day, and one drop counted."""

    def fetch(day: date) -> tuple[pd.DataFrame, dict[str, int]]:
        start = datetime(day.year, day.month, day.day, tzinfo=PHOENIX).astimezone(UTC)
        rows = [
            {
                "source": "airnow",
                "site_id": site,
                "poc": -1,
                "method_code": pd.NA,
                "time_utc": pd.Timestamp(start + timedelta(hours=h)),
                "value_ug_m3": value,
                "qualifier": pd.NA,
                "available_at_utc": pd.Timestamp(start + timedelta(hours=h + 3)),
            }
            for site in site_ids
            for h in range(24)
        ]
        df = pd.DataFrame(rows, columns=list(HOURLY_COLUMNS)).astype(HOURLY_COLUMNS)
        return df, {"unmatched_site": 5}

    return fetch


class Counting:
    """Wraps a fetch_day, counting calls per day; raises on the `fail_on`-th call if set."""

    def __init__(self, inner: Any, fail_on: int | None = None) -> None:
        self.inner, self.fail_on, self.n = inner, fail_on, 0
        self.calls: Counter[date] = Counter()

    def __call__(self, day: date) -> tuple[pd.DataFrame, dict[str, int]]:
        self.n += 1
        if self.fail_on is not None and self.n == self.fail_on:
            raise RuntimeError("network down")
        self.calls[day] += 1
        result: tuple[pd.DataFrame, dict[str, int]] = self.inner(day)
        return result


def run(store: MemoryStore, fetch: Any, first: date, last: date) -> Any:
    return run_download(store, fetch, first_day=first, last_day=last, now=lambda: NOW)


def days(first: date, last: date) -> list[date]:
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def test_the_period_is_d077s_inside_the_development_period() -> None:
    assert date(2019, 5, 28) == FIRST_DAY
    assert LAST_DAY == DEV_LAST == date(2024, 12, 31)


def test_parts_are_local_months_under_the_private_raw_prefix() -> None:
    assert PREFIX.startswith("raw/")
    assert MonthPart(2019, 5).key == "raw/airnow/hourly/month=2019-05.parquet"
    assert MANIFEST_KEY.startswith(PREFIX)


def test_the_full_period_is_68_months_clipped_at_both_ends() -> None:
    parts = plan_parts(first_day=FIRST_DAY, last_day=LAST_DAY, manifest_parts={})
    assert len(parts) == 68
    assert parts[0] == MonthPart(2019, 5)
    assert parts[-1] == MonthPart(2024, 12)
    assert parts[0].days(FIRST_DAY, LAST_DAY) == days(date(2019, 5, 28), date(2019, 5, 31))
    assert parts[-1].days(FIRST_DAY, LAST_DAY)[-1] == date(2024, 12, 31)
    assert len(MonthPart(2024, 2).days(FIRST_DAY, LAST_DAY)) == 29


@pytest.mark.parametrize(
    ("first", "last"),
    [
        (date(2024, 12, 1), date(2025, 1, 1)),
        (date(2019, 5, 27), date(2019, 6, 1)),
        (date(2024, 12, 5), date(2024, 12, 4)),
    ],
)
def test_days_outside_the_period_are_refused_before_any_fetch(first: date, last: date) -> None:
    store, fetch = MemoryStore(), Counting(fake_day())
    with pytest.raises(OutsidePeriodError, match="outside") as caught:
        run(store, fetch, first, last)
    assert isinstance(caught.value, ReportableError)
    assert fetch.n == 0
    assert store.objects == {}


def test_a_fresh_run_fetches_every_day_once_and_writes_valid_parts() -> None:
    store, fetch = MemoryStore(), Counting(fake_day())
    summary = run(store, fetch, date(2024, 1, 30), date(2024, 2, 2))
    assert set(fetch.calls) == set(days(date(2024, 1, 30), date(2024, 2, 2)))
    assert set(fetch.calls.values()) == {1}
    assert summary.fetched_parts == 2
    assert summary.rows == 4 * 24 * len(SITES)
    for part in (MonthPart(2024, 1), MonthPart(2024, 2)):
        raw = store.get(part.key)
        assert raw is not None
        df = pd.read_parquet(io.BytesIO(raw))
        validate_hourly(df.astype(HOURLY_COLUMNS))
        local = df["time_utc"].dt.tz_convert(PHOENIX).dt.date
        assert set(local) == set(part.days(date(2024, 1, 30), date(2024, 2, 2)))


def test_a_rerun_fetches_nothing() -> None:
    store = MemoryStore()
    run(store, fake_day(), date(2024, 1, 30), date(2024, 2, 2))
    again = Counting(fake_day())
    summary = run(store, again, date(2024, 1, 30), date(2024, 2, 2))
    assert again.n == 0
    assert summary.fetched_parts == 0


def test_an_interrupted_run_resumes_with_only_the_unfinished_months() -> None:
    store = MemoryStore()
    first, last = date(2024, 1, 30), date(2024, 3, 1)
    with pytest.raises(RuntimeError, match="network down"):
        run(store, Counting(fake_day(), fail_on=5), first, last)
    assert list(load_manifest(store)["parts"]) == [MonthPart(2024, 1).key]
    resumed = Counting(fake_day())
    run(store, resumed, first, last)
    assert set(resumed.calls) == set(days(date(2024, 2, 1), last))
    assert set(resumed.calls.values()) == {1}
    assert sorted(load_manifest(store)["parts"]) == [MonthPart(2024, m).key for m in (1, 2, 3)]


def test_a_crash_between_data_and_manifest_is_repaired_by_a_rerun() -> None:
    store = MemoryStore()
    real_put = store.put

    def put_then_die_on_manifest(key: str, data: bytes) -> None:
        if key == MANIFEST_KEY:
            raise RuntimeError("crash")
        real_put(key, data)

    store.put = put_then_die_on_manifest  # type: ignore[method-assign]
    with pytest.raises(RuntimeError, match="crash"):
        run(store, fake_day(), date(2024, 1, 30), date(2024, 1, 31))
    assert store.get(MonthPart(2024, 1).key) is not None
    store.put = real_put  # type: ignore[method-assign]
    again = Counting(fake_day())
    run(store, again, date(2024, 1, 30), date(2024, 1, 31))
    assert set(again.calls) == {date(2024, 1, 30), date(2024, 1, 31)}
    assert MonthPart(2024, 1).key in load_manifest(store)["parts"]


def test_the_manifest_never_claims_a_part_whose_data_write_failed() -> None:
    store = MemoryStore()
    real_put = store.put

    def fail_data(key: str, data: bytes) -> None:
        if key != MANIFEST_KEY:
            raise RuntimeError("upload failed")
        real_put(key, data)

    store.put = fail_data  # type: ignore[method-assign]
    with pytest.raises(RuntimeError, match="upload failed"):
        run(store, fake_day(), date(2024, 1, 30), date(2024, 1, 31))
    assert store.get(MANIFEST_KEY) is None


def test_the_manifest_records_each_days_drops_rows_checksum_and_utc_time() -> None:
    store = MemoryStore()
    run(store, fake_day(), date(2024, 1, 30), date(2024, 1, 31))
    entry = load_manifest(store)["parts"][MonthPart(2024, 1).key]
    raw = store.get(MonthPart(2024, 1).key)
    assert raw is not None
    assert entry["sha256"] == hashlib.sha256(raw).hexdigest()
    assert (entry["key"], entry["year"], entry["month"]) == (MonthPart(2024, 1).key, 2024, 1)
    assert entry["rows"] == 2 * 24 * len(SITES)
    assert entry["days"] == 2
    assert entry["drops"] == {
        "2024-01-30": {"unmatched_site": 5},
        "2024-01-31": {"unmatched_site": 5},
    }
    fetched = datetime.fromisoformat(entry["fetched_at_utc"])
    assert fetched == NOW
    assert fetched.utcoffset() == timedelta(0)


NAIVE = datetime(2026, 12, 4, 13, 0)  # noqa: DTZ001


@pytest.mark.parametrize("clock", [NAIVE, NOW.astimezone(CHICAGO)])
def test_a_clock_that_is_not_utc_is_refused_before_any_write(clock: datetime) -> None:
    store = MemoryStore()
    with pytest.raises(ValueError, match=r"^fetch time must be UTC$"):
        run_download(
            store,
            fake_day(),
            first_day=date(2024, 1, 31),
            last_day=date(2024, 1, 31),
            now=lambda: clock,
        )
    assert store.objects == {}


def test_a_day_with_no_rows_is_recorded_with_its_drops() -> None:
    def nothing(_day: date) -> tuple[pd.DataFrame, dict[str, int]]:
        empty = pd.DataFrame(columns=list(HOURLY_COLUMNS)).astype(HOURLY_COLUMNS)
        return empty, {"file_missing": 24}

    store = MemoryStore()
    summary = run(store, nothing, date(2024, 1, 31), date(2024, 1, 31))
    entry = load_manifest(store)["parts"][MonthPart(2024, 1).key]
    assert summary.rows == 0
    assert entry["rows"] == 0
    assert entry["drops"] == {"2024-01-31": {"file_missing": 24}}


def test_logs_show_progress_but_never_a_measurement(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    run(MemoryStore(), fake_day(value=SECRET_VALUE), date(2024, 1, 30), date(2024, 2, 1))
    assert "2 month(s) to fetch" in caplog.messages
    assert f"[1/2] 2024-01: 2 days, {2 * 24 * len(SITES)} rows" in caplog.messages
    assert str(SECRET_VALUE) not in caplog.text


def test_a_bucket_without_a_manifest_reads_as_an_empty_one() -> None:
    assert load_manifest(MemoryStore()) == {"version": 1, "parts": {}}


def test_the_pacer_spaces_calls_by_its_interval_and_never_waits_first() -> None:
    clock = {"t": 100.0}
    waits: list[float] = []

    def sleep(s: float) -> None:
        waits.append(s)
        clock["t"] += s

    pace = Pacer(0.25, monotonic=lambda: clock["t"], sleep=sleep)
    pace()
    assert waits == []
    clock["t"] += 0.1
    pace()
    assert waits == [pytest.approx(0.15)]
    clock["t"] += 1.0
    pace()
    assert waits == [pytest.approx(0.15)]


def test_the_pacer_does_not_sleep_when_exactly_the_interval_has_passed() -> None:
    clock = {"t": 100.0}
    waits: list[float] = []
    pace = Pacer(0.25, monotonic=lambda: clock["t"], sleep=waits.append)
    pace()
    clock["t"] += 0.25
    pace()
    assert waits == []


def test_one_real_day_through_fetch_local_day_requests_its_24_files_paced() -> None:
    requested: list[str] = []
    paced = {"n": 0}

    def pace() -> None:
        paced["n"] += 1

    def on_request(request: httpx.Request) -> None:
        pace()
        requested.append(request.url.path)

    client = httpx.Client(
        transport=day_transport(missing=frozenset({9})), event_hooks={"request": [on_request]}
    )
    store = MemoryStore()
    day = date(2024, 7, 4)
    run(store, lambda d: fetch_local_day(client, d, PHOENIX, SITES), day, day)
    assert paced["n"] == len(requested) == 24
    entry = json.loads(store.objects[MANIFEST_KEY])["parts"][MonthPart(2024, 7).key]
    assert entry["drops"]["2024-07-04"]["file_missing"] == 1
    df = pd.read_parquet(io.BytesIO(store.objects[MonthPart(2024, 7).key]))
    assert set(df["site_id"]) <= set(SITES)
    assert df["time_utc"].dt.tz_convert(PHOENIX).dt.date.eq(day).all()

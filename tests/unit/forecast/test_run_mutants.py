"""Gaps mutmut found in the forecast's own rules (#112): each test kills a surviving mutant.

- Dates come from the issue zone, never the process zone: Kiritimati (UTC+14) is a day ahead of
  Chicago at the issue time, so a dropped zone shows (POSIX only: WSL, CI and mutmut).
- A day's mean uses its local day's hours only: the next day's first hour is excluded.
- The record and the run's files are byte-stable: sorted keys, two-space indent, one newline.

#221 (#212's run left them): a too-early run's exact message, the reuse log line, the saved
report's `published_after_issue` count under that name, and the coverage check's months on
Phoenix's calendar (the run's `tz`). `day_means`' `itertuples(index=None)` and `_encode`'s
`"UTF-8"` are equivalent (falsy as `False`; the same codec), noted in the journal.
"""

import json
import logging
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from airwatch.forecast import record as rec
from airwatch.forecast.run import (
    TooEarlyError,
    _encode,
    day_means,
    latest_target_day,
    plan_for,
    run_daily,
)
from airwatch.observations.schema import concat_hourly
from airwatch.validation.checks import Window, run_checks
from tests.process_zone import CAN_MOVE_ZONE, SKIP_REASON, process_zone
from tests.unit.forecast.fakes import (
    ISSUE_AT,
    PHOENIX,
    SITES,
    TARGET,
    MemoryStore,
    fetcher,
    observed_day,
)
from tests.unit.validation.helpers import concat, frame, varying

EAST = "Pacific/Kiritimati"
zone_moves = pytest.mark.skipif(not CAN_MOVE_ZONE, reason=SKIP_REASON)


@zone_moves
def test_the_latest_target_day_ignores_the_process_zone() -> None:
    """05:00 Chicago on 11-21 is 01:00 on 11-22 in Kiritimati: still before 11-21's issue."""
    now = datetime(2026, 11, 21, 11, tzinfo=UTC)
    with process_zone(EAST):
        assert latest_target_day(now) == date(2026, 11, 21)


@zone_moves
def test_the_plans_issue_date_is_chicagos() -> None:
    with process_zone(EAST):
        assert plan_for(TARGET).issue_date == date(2026, 11, 20)


@zone_moves
def test_the_records_issue_date_is_chicagos() -> None:
    result = run_checks(
        frame([]),
        window=Window(ISSUE_AT - timedelta(days=1), ISSUE_AT),
        tz=PHOENIX,
        sites=(),
        now=ISSUE_AT,
    )
    with process_zone(EAST):
        built = rec.build_record(
            target_day=TARGET,
            issue_at_utc=ISSUE_AT,
            observed_day=TARGET - timedelta(days=2),
            generated_at_utc=ISSUE_AT,
            city_tz=str(PHOENIX),
            forecasts=[],
            no_forecast=[],
            validation=result,
            inputs={},
            method="persistence",
            model=None,
            persistence={"forecasts": [], "no_forecast": []},
        )
    assert built["issue_date"] == "2026-11-20"


def test_the_next_days_first_hour_never_joins_a_days_mean_or_its_hour_count() -> None:
    """The mean is guarded twice (the window, then the local-date groups), but the hours of a
    site without a valid day come from the window alone: 17, never 18 with the next day's."""
    day = date(2024, 3, 1)
    start = datetime(2024, 3, 1, 7, tzinfo=UTC)
    full, short = SITES
    in_day = concat(
        frame(varying(24), site=full, start=start, method="182"),
        frame(varying(17), site=short, start=start, method="182"),
    )
    next_hours = concat(
        frame([900.0], site=full, start=start + timedelta(hours=24), method="182"),
        frame([900.0], site=short, start=start + timedelta(hours=24), method="182"),
    )
    valid, missing = day_means(concat(in_day, next_hours), day, PHOENIX, SITES)
    assert list(valid) == [full]
    assert valid[full][0] == pytest.approx(sum(varying(24)) / 24)
    assert valid[full][1] == 24
    assert missing == {short: 17}


def _run(private: MemoryStore, *, now: datetime, publish: bool = True, late: int = 0) -> Any:
    rows = observed_day()
    if late:
        rows = concat_hourly([rows, observed_day(available_at=ISSUE_AT).iloc[:late]])
    return run_daily(
        TARGET,
        fetch_day=fetcher(rows),
        private=private,
        public=MemoryStore(),
        now=lambda: now,
        tz=PHOENIX,
        sites=SITES,
        publish=publish,
    )


def test_a_run_before_the_issue_time_names_the_day_and_the_time_it_waits_for() -> None:
    with pytest.raises(TooEarlyError) as caught:
        _run(MemoryStore(), now=ISSUE_AT - timedelta(seconds=1))
    assert str(caught.value) == "2026-11-21: issue time 2026-11-20T12:00:00+00:00 not reached"


@pytest.mark.parametrize("publish", [True, False], ids=["publishing", "dry"])
def test_a_reused_record_logs_its_day_and_whether_it_was_published(
    publish: bool, caplog: pytest.LogCaptureFixture
) -> None:
    private = MemoryStore()
    _run(private, now=ISSUE_AT)
    with caplog.at_level(logging.INFO, logger="airwatch.forecast.run"):
        _run(private, now=ISSUE_AT, publish=publish)
    assert caplog.messages[-1] == f"2026-11-21: record exists; reused (published: {publish})"


def test_the_saved_report_counts_hours_published_after_the_issue_under_their_name() -> None:
    private = MemoryStore()
    _run(private, now=ISSUE_AT, late=3)
    report = json.loads(private.objects[rec.report_key(TARGET)])
    dropped = next(f for f in report["findings"] if f["rule"] == "airnow_rows_dropped")
    assert dropped["items"] == [{"reason": "published_after_issue", "rows": 3}]
    assert dropped["count"] == 3


@zone_moves
def test_the_saved_coverage_gap_is_counted_on_phoenixs_month_never_the_process_zones() -> None:
    """30 Nov is one Phoenix day in one month, 24 hours expected. In Kiritimati's zone the
    month turns 3 hours into it, so a dropped zone splits it and dates the gap December."""
    target = date(2026, 12, 2)
    last_of_month = date(2026, 11, 30)
    issue_at = plan_for(target).issue_at_utc
    rows = observed_day(
        {SITES[1]: 17}, day=last_of_month, available_at=issue_at - timedelta(hours=3)
    )
    with process_zone(EAST):
        private = MemoryStore()
        run_daily(
            target,
            fetch_day=fetcher(rows, day=last_of_month),
            private=private,
            public=MemoryStore(),
            now=lambda: issue_at,
            tz=PHOENIX,
            sites=SITES,
            publish=True,
        )
    report = json.loads(private.objects[rec.report_key(target)])
    gap = next(f for f in report["findings"] if f["rule"] == "coverage_gap")
    assert gap["items"] == [{"site_id": SITES[1], "month": "2026-11", "hours": 17, "expected": 24}]


@pytest.mark.parametrize("encode", [_encode, rec.encode], ids=["run", "record"])
def test_files_are_written_byte_stable(encode: Any) -> None:
    assert encode({"b": 1, "a": [2]}) == b'{\n  "a": [\n    2\n  ],\n  "b": 1\n}\n'

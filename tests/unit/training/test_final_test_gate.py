"""T27's gate (#33 box 2; D-008, D-014, D-112), on moto: the freeze flag and the markers.

The single test read opens only with `--test-read-2025` and on or after the freeze day in
America/Chicago. It writes `started.json` (write-once, in the private bucket) before it hands
out the key, so a second run, or one racing it, is refused. A run that started and never
finished is refused too, unless one retry is asked for under a new D-entry while no output file
holds a test value; the retry has its own write-once marker, so there is only one. The
retry's entry names the retry in its heading and is dated on or after the start (D-115).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import boto3
import pytest
from moto import mock_aws

from airwatch.evaluation import charts
from airwatch.evaluation.guard import TestRead
from airwatch.storage import S3Store
from airwatch.timeutil import to_local
from airwatch.training import final_test
from airwatch.training.final_test import (
    FINISHED,
    FREEZE_DAY,
    FREEZE_TZ,
    RETRY,
    STARTED,
    Ask,
    GateError,
    close_gate,
    freeze_open,
    open_gate,
    outputs_hold_test_values,
    require_flag_and_clock,
)
from tests.process_zone import process_zone

BUCKET = "test-private-bucket"
OPEN = datetime(2026, 12, 23, 15, 0, tzinfo=UTC)
COMMIT = "0123456789abcdef0123456789abcdef01234567"
DECISIONS = (
    "## D-112 · 2026-12-16 · T27\n\n"
    "## D-113 · 2026-12-24 · Retry of the 2025 test read: the run crashed (#33)\n"
)


@pytest.fixture
def s3() -> Iterator[Any]:
    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket=BUCKET)
        client.put_bucket_versioning(Bucket=BUCKET, VersioningConfiguration={"Status": "Enabled"})
        yield client


@pytest.fixture
def store(s3: Any) -> S3Store:
    return S3Store(s3, BUCKET)


def ask(*, flag: bool = True, retry: str | None = None, now: datetime = OPEN) -> Ask:
    return Ask(flag=flag, retry=retry, now=now, commit=COMMIT)


def opened(store: S3Store, a: Ask, *, held: bool = False) -> TestRead:
    return open_gate(store, a, decisions=DECISIONS, outputs_hold_test_values=held)


def marker(store: S3Store, key: str) -> dict[str, Any] | None:
    raw = store.get(key)
    return None if raw is None else json.loads(raw)


def test_the_freeze_is_d014s_day_and_the_markers_sit_under_the_test_year() -> None:
    assert FREEZE_DAY.isoformat() == "2026-12-23"
    assert (STARTED, FINISHED, RETRY) == (
        "reports/test-read/2025/started.json",
        "reports/test-read/2025/finished.json",
        "reports/test-read/2025/retry.json",
    )


@pytest.mark.parametrize(
    ("now", "is_open"),
    [
        (datetime(2026, 12, 23, 5, 59, 59, tzinfo=UTC), False),
        (datetime(2026, 12, 23, 6, 0, tzinfo=UTC), True),
        (datetime(2026, 12, 22, 23, 59, tzinfo=UTC), False),
        (datetime(2027, 7, 1, 4, 59, tzinfo=UTC), True),
    ],
)
def test_the_freeze_opens_at_chicago_midnight(now: datetime, *, is_open: bool) -> None:
    assert freeze_open(now) is is_open


def test_a_naive_clock_is_refused() -> None:
    with pytest.raises(ValueError, match="naive datetime rejected"):
        freeze_open(datetime(2026, 12, 24, 12, 0))  # noqa: DTZ001  (the mistake under test)


def test_the_gate_opens_once_and_writes_started_first(store: S3Store) -> None:
    key = opened(store, ask())
    assert type(key) is TestRead
    assert marker(store, STARTED) == {
        "year": 2025,
        "at_utc": "2026-12-23T15:00:00+00:00",
        "commit": COMMIT,
        "retry": None,
    }
    assert marker(store, FINISHED) is None
    assert marker(store, RETRY) is None


def test_without_the_flag_nothing_is_written(store: S3Store) -> None:
    with pytest.raises(GateError, match=r"^the test read needs --test-read-2025 \(D-112\)$"):
        opened(store, ask(flag=False))
    assert store.list_keys("reports/") == []


def test_before_the_freeze_nothing_is_written(store: S3Store) -> None:
    late_on_the_22nd = datetime(2026, 12, 23, 5, 30, tzinfo=UTC)
    with pytest.raises(
        GateError,
        match=r"^the freeze opens on 2026-12-23 in America/Chicago \(D-014\); "
        r"it is 2026-12-22 there$",
    ):
        opened(store, ask(now=late_on_the_22nd))
    assert store.list_keys("reports/") == []


def test_a_finished_read_is_never_repeated(store: S3Store) -> None:
    opened(store, ask())
    close_gate(store, OPEN, COMMIT)
    with pytest.raises(GateError, match=r"^the 2025 test was read already: never twice \(D-008\)$"):
        opened(store, ask())
    with pytest.raises(GateError, match=r"^the 2025 test was read already"):
        opened(store, ask(retry="D-113"))
    assert marker(store, RETRY) is None


def test_a_second_start_is_refused(store: S3Store) -> None:
    opened(store, ask())
    with pytest.raises(
        GateError,
        match=r"^a test read started and never finished: "
        r"a retry needs a new D-entry and --retry-after-crash \(D-112\)$",
    ):
        opened(store, ask())


def test_a_race_lost_at_the_start_marker_is_refused(store: S3Store, monkeypatch: Any) -> None:
    monkeypatch.setattr(store, "create_if_absent", lambda _key, _data: False)
    with pytest.raises(GateError, match=r"^another test read started first \(D-112\)$"):
        opened(store, ask())


def test_close_refuses_a_second_finish(store: S3Store) -> None:
    opened(store, ask())
    close_gate(store, OPEN, COMMIT)
    first = marker(store, FINISHED)
    with pytest.raises(GateError, match=r"^the finished marker is there already \(D-112\)$"):
        close_gate(store, datetime(2026, 12, 24, tzinfo=UTC), COMMIT)
    assert marker(store, FINISHED) == first


def test_close_refuses_without_a_start(store: S3Store) -> None:
    with pytest.raises(GateError, match=r"^no test read has started \(D-112\)$"):
        close_gate(store, OPEN, COMMIT)
    assert store.list_keys("reports/") == []


def test_one_retry_after_a_crash_under_a_new_d_entry(store: S3Store) -> None:
    opened(store, ask())
    later = datetime(2026, 12, 24, 2, 0, tzinfo=UTC)
    key = opened(store, ask(retry="D-113", now=later))
    assert type(key) is TestRead
    assert marker(store, RETRY) == {
        "year": 2025,
        "at_utc": "2026-12-24T02:00:00+00:00",
        "commit": COMMIT,
        "retry": "D-113",
    }
    with pytest.raises(GateError, match=r"^the one retry is used already \(D-112\)$"):
        opened(store, ask(retry="D-113", now=later))
    close_gate(store, later, "f" * 40)
    assert marker(store, FINISHED) == {
        "year": 2025,
        "at_utc": "2026-12-24T02:00:00+00:00",
        "commit": "f" * 40,
        "retry": None,
    }


def test_a_retry_with_nothing_started_is_refused(store: S3Store) -> None:
    with pytest.raises(GateError, match=r"^nothing to retry: no test read has started \(D-112\)$"):
        opened(store, ask(retry="D-113"))
    assert store.list_keys("reports/") == []


@pytest.mark.parametrize(
    ("retry", "why"),
    [
        ("D-114", "D-114 is not in notes/DECISIONS.md"),
        ("D-112", "D-112 is not newer than D-112"),
        ("D-099", "D-099 is not newer than D-112"),
        ("113", "113 is not a D-entry's id"),
        ("D-1133", "D-1133 is not a D-entry's id"),
    ],
)
def test_a_retry_needs_a_new_d_entry_that_exists(store: S3Store, retry: str, why: str) -> None:
    opened(store, ask())
    with pytest.raises(GateError, match=rf"^the retry needs a new D-entry: {why} \(D-112\)$"):
        opened(store, ask(retry=retry))
    assert marker(store, RETRY) is None


UNRELATED = (
    "## D-112 · 2026-12-16 · T27's single read: its gate, its scope, its inputs, a proof on 2024"
    " (#33)\n\n"
    "## D-113 · 2026-12-16 · The weekly lock PR waits until the test read's results are merged"
    " (#33)\n"
)
NAMES = re.escape("doesn't name the retry: 'Retry of the 2025 test read' … '(#33)'")


def test_an_entry_unrelated_to_the_retry_is_refused(store: S3Store) -> None:
    """#369: D-113's real heading, newer than D-112 and in the file, is not a retry's entry."""
    opened(store, ask())
    with pytest.raises(
        GateError, match=rf"^the retry needs a new D-entry: D-113's heading {NAMES} \(D-115\)$"
    ):
        open_gate(store, ask(retry="D-113"), decisions=UNRELATED, outputs_hold_test_values=False)
    assert marker(store, RETRY) is None


def _entry(title: str, day: str = "2026-12-24", d_id: str = "D-113") -> str:
    return f"## D-112 · 2026-12-16 · T27\n\n## {d_id} · {day} · {title}\n"


@pytest.mark.parametrize(
    "title",
    [
        "A retry's D-entry names the retry and is dated on or after the start (#369)",
        "Retry of the 2025 test read: the run crashed",
        "Retry of the 2025 test read: the run crashed (#33) and more",
        "After the crash, Retry of the 2025 test read (#33)",
        "retry of the 2025 test read: lower case (#33)",
        "Retry of the 2024 test read: the wrong year (#33)",
        "Retry of the 2025 test reading (#33)",
    ],
)
def test_a_heading_that_doesnt_name_the_retry_is_refused(store: S3Store, title: str) -> None:
    opened(store, ask())
    with pytest.raises(
        GateError, match=rf"^the retry needs a new D-entry: D-113's heading {NAMES}"
    ):
        open_gate(
            store, ask(retry="D-113"), decisions=_entry(title), outputs_hold_test_values=False
        )
    assert marker(store, RETRY) is None


def test_another_entrys_retry_heading_doesnt_lend_its_name(store: S3Store) -> None:
    """Two new entries after a crash: only the one naming the retry passes, not its neighbour."""
    text = (
        "## D-112 · 2026-12-16 · T27\n\n"
        "## D-113 · 2026-12-24 · The drill's evening (#35)\n\n"
        "## D-114 · 2026-12-24 · Retry of the 2025 test read: the run crashed (#33)\n"
    )
    opened(store, ask())
    with pytest.raises(
        GateError, match=rf"^the retry needs a new D-entry: D-113's heading {NAMES}"
    ):
        open_gate(store, ask(retry="D-113"), decisions=text, outputs_hold_test_values=False)
    assert (
        type(open_gate(store, ask(retry="D-114"), decisions=text, outputs_hold_test_values=False))
        is TestRead
    )


TITLE = "Retry of the 2025 test read: the run crashed (#33)"


@pytest.mark.parametrize(
    ("start", "day"),
    [
        (datetime(2026, 12, 23, 15, 0, tzinfo=UTC), "2026-12-22"),
        (datetime(2026, 12, 24, 3, 0, tzinfo=UTC), "2026-12-22"),
        (datetime(2027, 7, 1, 12, 0, tzinfo=UTC), "2027-06-30"),
        (datetime(2027, 1, 5, 6, 0, tzinfo=UTC), "2027-01-04"),
    ],
)
def test_an_entry_dated_before_the_start_is_refused(
    store: S3Store, start: datetime, day: str
) -> None:
    """The start's date in Chicago: 15:00 UTC on 12-23 is 09:00 CST on 12-23, so 12-22 is before."""
    opened(store, ask(now=start))
    there = to_local(start, FREEZE_TZ).date()
    with pytest.raises(
        GateError,
        match=rf"^the retry needs a new D-entry: D-113 is dated {day}, before the read started "
        rf"on {there} in America/Chicago \(D-115\)$",
    ):
        open_gate(
            store,
            ask(retry="D-113", now=start),
            decisions=_entry(TITLE, day),
            outputs_hold_test_values=False,
        )
    assert marker(store, RETRY) is None


@pytest.mark.parametrize(
    ("start", "day"),
    [
        (datetime(2026, 12, 23, 15, 0, tzinfo=UTC), "2026-12-23"),
        (datetime(2026, 12, 24, 3, 0, tzinfo=UTC), "2026-12-23"),
        (datetime(2026, 12, 24, 5, 59, tzinfo=UTC), "2026-12-23"),
        (datetime(2027, 7, 1, 4, 30, tzinfo=UTC), "2027-06-30"),
        (datetime(2026, 12, 23, 15, 0, tzinfo=UTC), "2026-12-30"),
    ],
)
def test_an_entry_dated_on_or_after_the_start_in_chicago_is_accepted(
    store: S3Store, start: datetime, day: str
) -> None:
    """21:00 CST on 12-23 is 03:00 UTC on 12-24, and 23:30 CDT on 06-30 is 04:30 UTC on 07-01:
    an entry dated the Chicago day passes, though the UTC date is a day later."""
    opened(store, ask(now=start))
    key = open_gate(
        store,
        ask(retry="D-113", now=start),
        decisions=_entry(TITLE, day),
        outputs_hold_test_values=False,
    )
    assert type(key) is TestRead
    assert marker(store, RETRY)["retry"] == "D-113"  # type: ignore[index]


def test_the_start_date_reads_chicago_whatever_the_machines_zone(store: S3Store) -> None:
    start = datetime(2026, 12, 24, 3, 0, tzinfo=UTC)
    with process_zone("UTC"):
        opened(store, ask(now=start))
        key = open_gate(
            store,
            ask(retry="D-113", now=start),
            decisions=_entry(TITLE, "2026-12-23"),
            outputs_hold_test_values=False,
        )
    assert type(key) is TestRead


def test_a_superseded_retry_entry_and_its_successor_both_name_the_retry(s3: Any) -> None:
    text = (
        "## D-112 · 2026-12-16 · T27\n\n"
        f"## D-113 · 2026-12-24 · {TITLE}\n\n"
        "## D-114 · 2026-12-24 · Retry of the 2025 test read: D-113 refined (#33)\n"
    )
    for d_id in ("D-113", "D-114"):
        bucket = f"{BUCKET}-{d_id.lower()}"
        s3.create_bucket(Bucket=bucket)
        fresh = S3Store(s3, bucket)
        opened(fresh, ask())
        key = open_gate(fresh, ask(retry=d_id), decisions=text, outputs_hold_test_values=False)
        assert type(key) is TestRead
        assert marker(fresh, RETRY)["retry"] == d_id  # type: ignore[index]


def test_a_heading_date_that_isnt_a_date_is_refused(store: S3Store) -> None:
    opened(store, ask())
    with pytest.raises(
        GateError,
        match=r"^the retry needs a new D-entry: D-113's heading date 2026-13-01 is not a real date "
        r"\(D-115\)$",
    ):
        open_gate(
            store,
            ask(retry="D-113"),
            decisions=_entry(TITLE, "2026-13-01"),
            outputs_hold_test_values=False,
        )
    assert marker(store, RETRY) is None


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b"[]",
        b'{"year": 2025}',
        b'{"at_utc": 5}',
        b'{"at_utc": "not a time"}',
        b'{"at_utc": "2026-12-23T15:00:00"}',
    ],
)
def test_a_start_marker_that_cant_be_read_refuses_the_retry(store: S3Store, body: bytes) -> None:
    assert store.create_if_absent(STARTED, body)
    with pytest.raises(
        GateError,
        match=r"^the retry needs a new D-entry: the start marker's time can't be read \(D-115\)$",
    ):
        opened(store, ask(retry="D-113"))
    assert marker(store, RETRY) is None


def test_a_retry_is_refused_once_an_output_holds_a_test_value(store: S3Store) -> None:
    opened(store, ask())
    with pytest.raises(
        GateError, match=r"^an output file holds a test value: a retry would be a second read"
    ):
        open_gate(store, ask(retry="D-113"), decisions=DECISIONS, outputs_hold_test_values=True)
    assert marker(store, RETRY) is None


def test_the_flag_and_the_clock_are_checked_before_any_marker(store: S3Store) -> None:
    opened(store, ask())
    close_gate(store, OPEN, COMMIT)
    with pytest.raises(GateError, match=r"^the test read needs --test-read-2025"):
        opened(store, ask(flag=False))
    early = datetime(2026, 12, 20, tzinfo=UTC)
    with pytest.raises(GateError, match=r"^the freeze opens on"):
        opened(store, ask(now=early))


def _write_outputs(out: Path, *, results: dict[str, Any]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps(results), encoding="utf-8")
    for name in ("chart_months.json", "chart_bad_air.json"):
        (out / name).write_text(json.dumps(charts.pending(name, "tcn")), encoding="utf-8")
    chart = {"panels": [{"panel": "main", "test": {"forecaster": None, "mae": None}}]}
    (out / "chart_models.json").write_text(json.dumps(chart), encoding="utf-8")


def _null_results() -> dict[str, Any]:
    blank = {"mae": None, "gap": None, "ci_low": None, "ci_high": None, "verdict": None}
    return {
        "headline": {"model": "tcn", "test_mae": None, "skill_vs_persistence": None},
        "test_vs": {name: dict(blank) for name in ("persistence", "climatology", "cams")},
    }


def test_pending_outputs_hold_no_test_value(tmp_path: Path) -> None:
    _write_outputs(tmp_path, results=_null_results())
    assert outputs_hold_test_values(tmp_path) is False


def test_a_filled_test_key_counts(tmp_path: Path) -> None:
    filled = _null_results()
    filled["test_vs"]["cams"]["verdict"] = "better"
    _write_outputs(tmp_path, results=filled)
    assert outputs_hold_test_values(tmp_path) is True


@pytest.mark.parametrize(
    ("name", "field"),
    [
        ("chart_months.json", "mae"),
        ("chart_months.json", "rows"),
        ("chart_bad_air.json", "bad_air_days"),
        ("chart_bad_air.json", "called"),
        ("chart_bad_air.json", "recall"),
        ("chart_models.json", "test"),
    ],
)
def test_a_filled_chart_counts(tmp_path: Path, name: str, field: str) -> None:
    _write_outputs(tmp_path, results=_null_results())
    data: dict[str, Any]
    if name == "chart_models.json":
        data = {"panels": [{"panel": "main", "test": {"forecaster": "tcn", "mae": None}}]}
    else:
        data = charts.pending(name, "tcn")
    if field == "mae":
        data["months"][4]["mae"]["tcn"] = 3.25
    elif field == "rows":
        data["months"][4]["rows"] = 0
    elif field == "bad_air_days":
        data["bad_air_days"] = 0
    elif field in {"called", "recall"}:
        data["bars"][0][field] = 0
    (tmp_path / name).write_text(json.dumps(data), encoding="utf-8")
    assert outputs_hold_test_values(tmp_path) is True


def test_a_missing_output_file_counts_as_unknown_so_held(tmp_path: Path) -> None:
    _write_outputs(tmp_path, results=_null_results())
    (tmp_path / "chart_bad_air.json").unlink()
    assert outputs_hold_test_values(tmp_path) is True


def test_the_module_is_the_keys_one_creator() -> None:
    assert final_test.__name__ == "airwatch.training.final_test"


def test_the_clock_reads_chicago_whatever_the_machines_zone() -> None:
    """On a UTC machine, 03:00 UTC on 23 December is still the 22nd in Chicago: shut."""
    with process_zone("UTC"):
        assert freeze_open(datetime(2026, 12, 23, 3, 0, tzinfo=UTC)) is False
        assert freeze_open(datetime(2026, 12, 23, 6, 0, tzinfo=UTC)) is True
        with pytest.raises(GateError, match=r"it is 2026-12-21 there$"):
            require_flag_and_clock(ask(now=datetime(2026, 12, 22, 3, 0, tzinfo=UTC)))

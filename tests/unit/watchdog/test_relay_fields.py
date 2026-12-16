"""The flag relay's field checks and Monday's drift-summary check (#235; D-087, D-088, D-089).

- A flag file's fields are checked strictly, and a refusal names the file and the field, never
  a value (#56).
- Mondays at 09:00, a missing weekly drift summary emails; the watchdog starts nothing for it.
- The relay reads the files the pipeline's own writers make, under their real keys.
"""

import json
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from airwatch.forecast.record import record_key
from airwatch.monitoring import flags, retrain, weekly
from airwatch.storage import S3Store
from airwatch.watchdog import handler as wd
from tests.unit.watchdog.moto_aws import (
    BUCKET,
    Aws,
)
from tests.unit.watchdog.relay_fakes import (
    DRIFT,
    DRIFT_KEY,
    LATER,
    MONDAY,
    NOTE,
    NOTE_KEY,
    RETRAIN,
    RETRAIN_KEY,
    RETRY,
    VERIFY,
    FakeGitHub,
    check,
    put,
    ready,
)


def _refused(aws: Aws, key: str, body: object) -> str:
    ready(aws)
    put(aws, key, body)
    github = FakeGitHub()
    with pytest.raises(wd.WatchdogError):
        check(aws, github)
    [error] = aws.emails()
    assert github.creates == []
    assert aws.keys("reports/flag-relay/") == []
    return error["message"]


NAMES = "columns isn't a list of distinct names"
NOT_UTC = "written_at_utc isn't a UTC time"
DRIFT_FIELDS = "its fields aren't a drift file's"


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"columns": ["pm25 = 35.2", "temp_2m"]}, NAMES),
        ({"columns": []}, NAMES),
        ({"columns": ["temp_2m", "temp_2m"]}, NAMES),
        ({"columns": "temp_2m"}, NAMES),
        ({"count": 3}, "count isn't the number of columns"),
        ({"count": True}, "count isn't a positive whole number"),
        ({"rule": "drift rule"}, "rule isn't a decision's number"),
        ({"run_day": "2026-12-07"}, "run_day isn't the day in its key"),
        ({"run_day": 20261214}, "run_day isn't a date"),
        ({"run_day": "2026-02-30"}, "run_day isn't a date"),
        ({"written_at_utc": "2026-12-14T13:05:00"}, NOT_UTC),
        ({"written_at_utc": "soon"}, NOT_UTC),
        ({"written_at_utc": 35.2}, NOT_UTC),
        ({"value": 35.2}, DRIFT_FIELDS),
        ({"kind": "retrain"}, DRIFT_FIELDS),
    ],
)
def test_a_drift_flag_out_of_shape_is_refused_by_field_never_by_value(
    aws: Aws, change: dict[str, Any], why: str
) -> None:
    message = _refused(aws, DRIFT_KEY, {**DRIFT, **change})
    assert message == f"The watchdog failed: drift/week=2026-12-14/flag.json: {why}"


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"streak_start": "2026-12-14"}, "streak_start isn't before the flagged day"),
        ({"streak_start": "2026-12-13"}, "streak_start isn't before the flagged day"),
        ({"streak_days": 0}, "streak_days isn't a positive whole number"),
        ({"streak_days": "14"}, "streak_days isn't a positive whole number"),
        ({"day": "2026-12-12"}, "day isn't the day in its key"),
    ],
)
def test_a_retrain_flag_out_of_shape_is_refused(aws: Aws, change: dict[str, Any], why: str) -> None:
    message = _refused(aws, RETRAIN_KEY, {**RETRAIN, **change})
    assert message == f"The watchdog failed: retrain/day=2026-12-13/flag.json: {why}"


SHAPE = "failed isn't a list of days and errors"
BAD_ERROR = "failed holds an error that isn't a type name"


@pytest.mark.parametrize(
    ("failed", "why"),
    [
        ([], SHAPE),
        ([{"day": "2026-12-12"}], SHAPE),
        ([{"day": "2026-12-12", "error": "KeyError", "value": 35.2}], SHAPE),
        (["x"], SHAPE),
        ("x", SHAPE),
        ([{"day": "2026-12-12", "error": "35.2 µg"}], BAD_ERROR),
        ([{"day": "the 12th", "error": "KeyError"}], "day isn't a date"),
    ],
)
def test_a_scoring_note_out_of_shape_is_refused(aws: Aws, failed: object, why: str) -> None:
    message = _refused(aws, NOTE_KEY, {**NOTE, "failed": failed})
    assert message == f"The watchdog failed: scoring/forecast_date=2026-12-14/note.json: {why}"


@pytest.mark.parametrize(
    "key",
    [
        "reports/flags/drift/week=2026-12-14/flag.txt",
        "reports/flags/drift/week=2026-13-14/flag.json",
        "reports/flags/scoring/forecast_date=2026-12-14/flag.json",
        "reports/flags/other/day=2026-12-14/flag.json",
        "reports/flags/drill/drill/drift/week=2026-12-14/flag.json",
    ],
)
def test_an_unknown_file_under_the_flags_is_refused_by_key(aws: Aws, key: str) -> None:
    name = key.removeprefix("reports/flags/")
    expected = f"The watchdog failed: {name}: not a flag file this relay knows"
    assert _refused(aws, key, DRIFT) == expected


def test_a_file_that_isnt_json_is_refused(aws: Aws) -> None:
    assert _refused(aws, DRIFT_KEY, b"\xff not json") == (
        "The watchdog failed: drift/week=2026-12-14/flag.json: isn't JSON"
    )


def test_monday_0900_without_the_drift_summary_emails_and_starts_nothing(aws: Aws) -> None:
    ready(aws)
    aws.s3.delete_object(Bucket=BUCKET, Key=weekly.summary_key(MONDAY))
    github = FakeGitHub()
    result = check(aws, github, event=VERIFY, now=LATER)
    assert result["drift"] == "missing"
    [email] = aws.emails()
    assert email["subject"] == "[pm25-forecast] weekly drift check missing (2026-12-14)"
    assert email["message"] == (
        "No weekly drift summary for Monday 2026-12-14 by 09:00 Chicago: the 07:00 weekly-drift "
        "run didn't finish. Check its runs in Prefect Cloud. The watchdog starts nothing for it."
    )
    assert github.creates == []


def test_monday_0900_with_the_drift_summary_is_silent(aws: Aws) -> None:
    ready(aws)
    assert check(aws, FakeGitHub(), event=VERIFY, now=LATER)["drift"] == "present"
    assert aws.emails() == []


def test_the_drift_summary_is_checked_only_on_monday_at_0900(aws: Aws) -> None:
    ready(aws, date(2026, 12, 15))
    tuesday = {"mode": "verify", "scheduled_time": "2026-12-15T15:00:00Z"}
    at = datetime(2026, 12, 15, 15, tzinfo=UTC)
    assert check(aws, FakeGitHub(), event=tuesday, now=at)["drift"] == "not due"
    ready(aws)
    aws.s3.delete_object(Bucket=BUCKET, Key=weekly.summary_key(MONDAY))
    assert "drift" not in check(aws, FakeGitHub(), event=RETRY)
    assert aws.emails() == []


def test_a_drill_verify_on_monday_says_drill_when_the_summary_is_missing(aws: Aws) -> None:
    put(aws, record_key(MONDAY + timedelta(days=1)), {})
    put(aws, f"reports/lock-runs/date={MONDAY}/run-drill.json", {"run_id": 1})
    drill = {**VERIFY, "drill": True}
    check(aws, FakeGitHub(), event=drill, now=datetime(2026, 12, 13, 20, tzinfo=UTC))
    [email] = aws.emails()
    assert email["subject"] == "[pm25-forecast] DRILL weekly drift check missing (2026-12-14)"


def test_it_uses_the_pipelines_keys() -> None:
    assert wd.FLAGS_PREFIX == flags.PREFIX
    assert wd.drift_summary_key(MONDAY) == weekly.summary_key(MONDAY)
    assert not wd.RELAY_PREFIX.startswith(flags.PREFIX)


def test_it_relays_the_files_the_pipeline_writes(aws: Aws) -> None:
    """The real writers' bodies, under their real keys: drift, retrain and a scoring note."""
    ready(aws)
    store = S3Store(aws.s3, BUCKET)
    written = datetime(2026, 12, 14, 13, 5, tzinfo=UTC)
    summary = {"run_day": MONDAY.isoformat(), "drifted": ["pm25_lag1"], "decision": "D-086"}
    store.create_if_absent(
        weekly.flag_key(MONDAY), json.dumps(weekly.flag_body(summary, written)).encode()
    )
    flag = retrain.RetrainFlag(day=date(2026, 12, 13), streak_start=date(2026, 11, 30))
    store.create_if_absent(
        flags.retrain_key(flag.day), json.dumps(flags._retrain_body(flag, written)).encode()
    )
    note = flags._note_body(MONDAY, [(date(2026, 12, 12), "KeyError")], written)
    store.create_if_absent(flags.note_key(MONDAY), json.dumps(note).encode())
    github = FakeGitHub()
    result = check(aws, github)
    assert sorted(result["flags"]) == [
        "drift/week=2026-12-14/flag.json",
        "retrain/day=2026-12-13/flag.json",
        "scoring/forecast_date=2026-12-14/note.json",
    ]
    assert len(aws.emails()) == 3
    assert len(github.creates) == 2

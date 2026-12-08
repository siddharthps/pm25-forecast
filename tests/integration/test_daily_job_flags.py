"""The daily job's flag files (#233, D-087): the retrain rule judged, a failed scoring noted.

A failed scoring writes one note for the watchdog's email, never on a dry run; a failure while
judging or writing fails the run after its last step, never its forecast, scores or CAMS. These
tests sit apart from `test_daily_job.py` so pytest-xdist (`loadfile`, D-085) runs them on another
worker: that file alone already sets the suite's wall time.
"""

import json
import logging
from datetime import date
from typing import Any

import pytest

from airwatch.forecast.job import JobFailedError
from airwatch.forecast.publish import HISTORY_KEY
from airwatch.forecast.record import record_key, score_key
from airwatch.monitoring import flags as monitoring_flags
from airwatch.monitoring.score import ScoringError
from airwatch.storage import S3Store
from airwatch.weather.cams_save import cams_key
from tests.integration.test_daily_job import (
    SCORED_DAY,
    _infra_private_prefixes,
    _job,
    _later_job,
    _ledger,
    _messages,
)
from tests.unit.forecast.fakes import PRIVATE, PUBLIC, object_versions

NOTE_KEY = "reports/flags/scoring/forecast_date=2026-11-24/note.json"


def test_a_failed_score_writes_one_note_for_the_watchdog(s3: Any) -> None:
    """#233: D-042's email for a failed scoring is a note the watchdog relays (D-087)."""
    _job(s3, publish=True)
    for _ in range(2):
        with pytest.raises(ScoringError, match="2026-11-21"):
            _later_job(s3, publish=True, fail={SCORED_DAY})
    note = json.loads(S3Store(s3, PRIVATE).get(NOTE_KEY) or b"")
    assert note["failed"] == [{"day": "2026-11-21", "error": "ConnectionError"}]
    assert object_versions(s3, PRIVATE, NOTE_KEY) == 1
    assert object_versions(s3, PRIVATE, cams_key(date(2026, 11, 24))) == 1
    assert object_versions(s3, PRIVATE, record_key(date(2026, 11, 24))) == 1


def test_a_dry_run_with_a_failed_score_writes_no_note(s3: Any) -> None:
    _job(s3, publish=True)
    with pytest.raises(ScoringError):
        _later_job(s3, publish=False, fail={SCORED_DAY})
    assert object_versions(s3, PRIVATE, NOTE_KEY) == 0


def test_a_scored_run_judges_the_rule_and_writes_no_note(
    s3: Any, caplog: pytest.LogCaptureFixture
) -> None:
    _job(s3, publish=True)
    with caplog.at_level(logging.INFO, logger="airwatch"):
        outcome = _later_job(s3, publish=True)
    assert (
        "2026-11-24: retrain rule judged through 2026-11-21, 0 flag(s), 0 file(s) written"
        in _messages(caplog)
    )
    assert outcome.flags is not None
    assert outcome.flags.settled_through == SCORED_DAY
    assert (outcome.flags.retrain, outcome.flags.note, outcome.flags.written) == ((), None, ())


def _failing_flags(*_: Any, **__: Any) -> Any:
    raise ConnectionError("S3 unreachable at s3://private/reports/flags")


def test_a_flags_failure_fails_the_run_last_never_its_forecast_scores_or_cams(
    s3: Any, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _job(s3, publish=True)
    monkeypatch.setattr(monitoring_flags, "check", _failing_flags)
    with (
        caplog.at_level(logging.ERROR, logger="airwatch"),
        pytest.raises(JobFailedError, match="daily job failed: ConnectionError"),
    ):
        _later_job(s3, publish=True)
    assert object_versions(s3, PRIVATE, score_key(SCORED_DAY)) == 1
    assert object_versions(s3, PRIVATE, cams_key(date(2026, 11, 24))) == 1
    history = json.loads(S3Store(s3, PUBLIC).get(HISTORY_KEY) or b"")
    assert any("score" in d for d in history["days"])
    assert len(_ledger(s3)) == 2
    assert "2026-11-24: flags failed (ConnectionError)" in _messages(caplog)
    assert not any("s3://" in r.getMessage() for r in caplog.records)


def test_a_failed_score_and_a_flags_failure_raise_the_scoring_error(
    s3: Any, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _job(s3, publish=True)
    monkeypatch.setattr(monitoring_flags, "check", _failing_flags)
    with caplog.at_level(logging.ERROR, logger="airwatch"), pytest.raises(ScoringError):
        _later_job(s3, publish=True, fail={SCORED_DAY})
    assert "2026-11-24: flags failed (ConnectionError)" in _messages(caplog)
    assert len(_ledger(s3)) == 2


def test_the_note_is_a_key_the_role_may_write(s3: Any) -> None:
    _job(s3, publish=True)
    with pytest.raises(ScoringError):
        _later_job(s3, publish=True, fail={SCORED_DAY})
    assert NOTE_KEY.startswith(tuple(_infra_private_prefixes()))
    assert object_versions(s3, PRIVATE, NOTE_KEY) == 1

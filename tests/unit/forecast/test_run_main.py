"""The daily forecast's command line (#335): `python -m airwatch.forecast.run`.

- A manual run is a dry run: `publish` is on only with `--publish`.
- The record goes to the private bucket and the public file to the public one, never swapped.
- The exit code is 1 on a crash and on a fallback to persistence, 0 only on a clean run, so
  the scheduler and the alerts see every failure; a crash's log line names the type only.
- The run's day, clock, zone, monitors and model rule come from the settings and the clock.

`run_daily` is swapped for a recorder: it writes one marker through each store it is given and
returns the outcome the test chose. moto stands in for S3 (tests/unit/edges.py).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime
from typing import Any

import pytest

from airwatch.forecast import run
from airwatch.forecast.run import RunOutcome
from airwatch.observations import airnow
from airwatch.observations.sites import TRAINING_SITES
from tests.unit.edges import (
    PRIVATE_BUCKET,
    PROFILE,
    PUBLIC_BUCKET,
    REGION,
    TOKYO,
    FakeAws,
    FakeClient,
    fake_aws,
    fake_httpx,
    frozen_datetime,
    settings,
    use_settings,
)

NOW = datetime(2026, 12, 15, 13, tzinfo=UTC)
CLEAN = RunOutcome(status="recorded", record={}, published=True)

pytestmark = pytest.mark.usefixtures("aws")


class Recorder:
    def __init__(self, outcome: RunOutcome | Exception) -> None:
        self.outcome = outcome
        self.calls: list[tuple[date, dict[str, Any]]] = []

    def __call__(self, target: date, **kwargs: Any) -> RunOutcome:
        self.calls.append((target, kwargs))
        kwargs["private"].put("marker", b"private")
        kwargs["public"].put("marker", b"public")
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome

    def only(self) -> tuple[date, dict[str, Any]]:
        [call] = self.calls
        return call


def _recorder(asked: list[tuple[Any, ...]], answer: str) -> Callable[..., str]:
    def fetch(*args: Any) -> str:
        asked.append(args)
        return answer

    return fetch


@pytest.fixture
def aws(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeAws]:
    fake_httpx(monkeypatch)
    monkeypatch.setattr(run, "configure", lambda: None)
    monkeypatch.setattr(run, "datetime", frozen_datetime(NOW))
    use_settings(monkeypatch, settings(model_required=True))
    with fake_aws(monkeypatch) as fake:
        yield fake


@pytest.fixture
def daily(monkeypatch: pytest.MonkeyPatch) -> Callable[[RunOutcome | Exception], Recorder]:
    def install(outcome: RunOutcome | Exception) -> Recorder:
        recorder = Recorder(outcome)
        monkeypatch.setattr(run, "run_daily", recorder)
        return recorder

    return install


def test_a_manual_run_is_a_dry_run(daily: Callable[..., Recorder]) -> None:
    recorder = daily(CLEAN)
    run.main([])
    assert recorder.only()[1]["publish"] is False


def test_only_the_publish_flag_publishes(daily: Callable[..., Recorder]) -> None:
    recorder = daily(CLEAN)
    run.main(["--publish"])
    assert recorder.only()[1]["publish"] is True


def test_the_private_and_public_stores_write_to_their_own_buckets(
    aws: FakeAws, daily: Callable[..., Recorder]
) -> None:
    daily(CLEAN)
    run.main([])
    assert aws.objects(PRIVATE_BUCKET) == {"marker": b"private"}
    assert aws.objects(PUBLIC_BUCKET) == {"marker": b"public"}
    assert aws.sessions == [{"profile_name": PROFILE, "region_name": REGION}]


def test_a_clean_run_exits_0_and_logs_its_status(
    daily: Callable[..., Recorder], caplog: pytest.LogCaptureFixture
) -> None:
    daily(CLEAN)
    with caplog.at_level(logging.INFO, logger=run.log.name):
        assert run.main(["--target-day", "2026-12-16"]) == 0
    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (logging.INFO, "2026-12-16: recorded")
    ]


def test_a_fallback_exits_1_and_logs_it(
    daily: Callable[..., Recorder], caplog: pytest.LogCaptureFixture
) -> None:
    daily(RunOutcome(status="recorded", record={}, published=True, fallback="model_missing"))
    with caplog.at_level(logging.INFO, logger=run.log.name):
        code = run.main(["--target-day", "2026-12-16"])
    assert code == 1
    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (logging.ERROR, "2026-12-16: recorded, fell back to persistence (model_missing)")
    ]


def test_a_crash_exits_1_and_logs_its_type_only(
    daily: Callable[..., Recorder], caplog: pytest.LogCaptureFixture
) -> None:
    daily(RuntimeError("a value 12.3 that must not reach the log"))
    with caplog.at_level(logging.INFO, logger=run.log.name):
        code = run.main(["--target-day", "2026-12-16"])
    assert code == 1
    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (logging.ERROR, "2026-12-16: forecast FAILED: RuntimeError")
    ]


def test_the_run_is_given_its_day_clock_zone_monitors_and_model_rule(
    daily: Callable[..., Recorder],
) -> None:
    recorder = daily(CLEAN)
    run.main([])
    target, kwargs = recorder.only()
    assert target == run.latest_target_day(NOW)
    assert kwargs["now"]() == NOW
    assert kwargs["tz"] is TOKYO
    assert kwargs["sites"] is TRAINING_SITES
    assert kwargs["model_required"] is True


def test_a_given_target_day_wins(daily: Callable[..., Recorder]) -> None:
    recorder = daily(CLEAN)
    run.main(["--target-day", "2026-12-01"])
    assert recorder.only()[0] == date(2026, 12, 1)


def test_the_day_fetcher_asks_airnow_in_the_city_zone(
    daily: Callable[..., Recorder], monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[tuple[Any, ...]] = []
    monkeypatch.setattr(airnow, "fetch_local_day", _recorder(asked, "frame"))
    recorder = daily(CLEAN)
    run.main([])
    [made] = FakeClient.made
    assert made.kwargs == {"timeout": 60}
    assert made.closed
    assert recorder.only()[1]["fetch_day"](date(2026, 12, 14)) == "frame"
    assert asked == [(made, date(2026, 12, 14), TOKYO, TRAINING_SITES)]

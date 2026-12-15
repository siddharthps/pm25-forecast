"""The backfill's command line (#335): `python -m airwatch.features.backfill`.

- A run is a dry run unless `--apply`, and its log line says which it was.
- The rows are kept in the private bucket only.
- The day fetcher asks AirNow in the city's zone for the training monitors, and the archive
  fetcher asks for the GFS archive at the site's own place and days, on the UTC clock.

`backfill` is swapped for a recorder that writes one marker through the store it is given.
moto stands in for S3 (tests/unit/edges.py).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime
from typing import Any

import pytest

from airwatch import logutil
from airwatch.features import backfill
from airwatch.observations import airnow
from airwatch.observations.sites import TRAINING_SITES
from airwatch.weather import openmeteo
from airwatch.weather.openmeteo import Query, Source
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
OUT = backfill.Outcome(
    first_daily=date(2026, 12, 10),
    days=[date(2026, 11, 12), date(2026, 12, 9)],
    kept=3,
    already=1,
    rows=56,
)


class Recorder:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def __call__(self, **kwargs: Any) -> backfill.Outcome:
        self.calls.append(kwargs)
        kwargs["store"].put("marker", b"private")
        return OUT

    def only(self) -> dict[str, Any]:
        [call] = self.calls
        return call


def _recorder(asked: list[tuple[Any, ...]], answer: str) -> Callable[..., str]:
    def fetch(*args: Any) -> str:
        asked.append(args)
        return answer

    return fetch


@pytest.fixture
def recorder(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Recorder, FakeAws]]:
    fake_httpx(monkeypatch)
    monkeypatch.setattr(logutil, "configure", lambda: None)
    monkeypatch.setattr(backfill, "datetime", frozen_datetime(NOW))
    use_settings(monkeypatch, settings())
    made = Recorder()
    monkeypatch.setattr(backfill, "backfill", made)
    with fake_aws(monkeypatch) as fake:
        yield made, fake


def test_a_run_is_a_dry_run_unless_apply(
    recorder: tuple[Recorder, FakeAws], caplog: pytest.LogCaptureFixture
) -> None:
    made, _ = recorder
    with caplog.at_level(logging.INFO, logger=backfill.log.name):
        assert backfill.main([]) == 0
    assert made.only()["apply"] is False
    assert [r.getMessage() for r in caplog.records] == [backfill.summary(OUT, apply=False)]


def test_apply_keeps_the_rows_and_says_so(
    recorder: tuple[Recorder, FakeAws], caplog: pytest.LogCaptureFixture
) -> None:
    made, _ = recorder
    with caplog.at_level(logging.INFO, logger=backfill.log.name):
        assert backfill.main(["--apply"]) == 0
    assert made.only()["apply"] is True
    assert [r.getMessage() for r in caplog.records] == [backfill.summary(OUT, apply=True)]


def test_the_rows_go_to_the_private_bucket_only(recorder: tuple[Recorder, FakeAws]) -> None:
    _, aws = recorder
    backfill.main([])
    assert aws.objects(PRIVATE_BUCKET) == {"marker": b"private"}
    assert aws.objects(PUBLIC_BUCKET) == {}
    assert aws.sessions == [{"profile_name": PROFILE, "region_name": REGION}]


def test_the_run_is_given_the_city_zone_and_the_training_monitors(
    recorder: tuple[Recorder, FakeAws],
) -> None:
    made, _ = recorder
    backfill.main([])
    call = made.only()
    assert call["tz"] is TOKYO
    assert call["sites"] == tuple(TRAINING_SITES)


def test_the_day_fetcher_asks_airnow_in_the_city_zone(
    recorder: tuple[Recorder, FakeAws], monkeypatch: pytest.MonkeyPatch
) -> None:
    made, _ = recorder
    asked: list[tuple[Any, ...]] = []
    monkeypatch.setattr(airnow, "fetch_local_day", _recorder(asked, "frame"))
    backfill.main([])
    [client] = FakeClient.made
    assert client.kwargs == {"timeout": 60}
    assert client.closed
    assert made.only()["fetch_day"](date(2026, 11, 20)) == "frame"
    assert asked == [(client, date(2026, 11, 20), TOKYO, tuple(TRAINING_SITES))]


def test_the_archive_fetcher_asks_for_the_gfs_archive_at_the_site(
    recorder: tuple[Recorder, FakeAws], monkeypatch: pytest.MonkeyPatch
) -> None:
    made, _ = recorder
    asked: list[tuple[Any, Query, datetime]] = []

    def fetch_hourly(client: Any, query: Query, *, now: Any) -> str:
        asked.append((client, query, now()))
        return "hours"

    monkeypatch.setattr(openmeteo, "fetch_hourly", fetch_hourly)
    backfill.main([])
    site = TRAINING_SITES[0]
    start, end = date(2026, 11, 12), date(2026, 12, 9)
    assert made.only()["fetch_archive"](site, start, end) == "hours"
    [client] = FakeClient.made
    assert asked == [(client, Query.for_site(Source.GFS_ARCHIVE, site, start, end), NOW)]

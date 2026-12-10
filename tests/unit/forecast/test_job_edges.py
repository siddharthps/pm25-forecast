"""The daily job's real edges (#240): each builder hands its one outside call the right arguments.

Each test swaps the outside call for a recorder, so no socket opens and no AWS session starts.
The settings use Asia/Tokyo, whose local day spans other UTC days than Phoenix's, so a builder
that dropped the city's zone would ask for the wrong hours.
"""

from collections.abc import Callable
from contextlib import ExitStack
from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo

import boto3
import httpx
import pandas as pd
import pytest

from airwatch.config import Settings
from airwatch.forecast import job
from airwatch.observations import airnow
from airwatch.weather import cams, openmeteo

TOKYO = ZoneInfo("Asia/Tokyo")
TARGET = date(2026, 12, 10)
SITE = "040134003"
NOW = datetime(2026, 12, 9, 13, tzinfo=UTC)


def _now() -> datetime:
    return NOW


def _settings() -> Settings:
    return Settings(
        _env_file=None,
        data_bucket="private-bucket",
        public_bucket="public-bucket",
        aws_profile="pm25-test",
        aws_region="eu-west-2",
        city_tz=TOKYO,
    )


class FakeClient:
    """Stands in for `httpx.Client`: records how it was made and whether it was closed."""

    made: list["FakeClient"]

    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.closed = False
        FakeClient.made.append(self)

    def __enter__(self) -> "FakeClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.closed = True


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Callable[[], FakeClient]:
    FakeClient.made = []
    monkeypatch.setattr(httpx, "Client", FakeClient)

    def only() -> FakeClient:
        [made] = FakeClient.made
        return made

    return only


def _check_client(made: FakeClient, stack: ExitStack) -> None:
    assert made.kwargs == {"timeout": 60}
    assert not made.closed
    stack.close()
    assert made.closed, "the client is closed with the run's stack"


def test_the_s3_client_uses_the_settings_profile_and_region(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sessions: list[dict[str, Any]] = []
    clients: list[str] = []

    class FakeSession:
        def __init__(self, **kwargs: Any) -> None:
            sessions.append(kwargs)

        def client(self, name: str) -> str:
            clients.append(name)
            return "s3-client"

    monkeypatch.setattr(boto3, "Session", FakeSession)
    assert job._real_s3(_settings()) == "s3-client"
    assert sessions == [{"profile_name": "pm25-test", "region_name": "eu-west-2"}]
    assert clients == ["s3"]


def test_the_airnow_fetch_asks_for_the_citys_day_and_monitors_in_order(
    monkeypatch: pytest.MonkeyPatch, client: Callable[[], FakeClient]
) -> None:
    calls: list[tuple[Any, ...]] = []
    reply = (pd.DataFrame(), {"dropped": 0})

    def fetch_local_day(*args: Any) -> tuple[pd.DataFrame, dict[str, int]]:
        calls.append(args)
        return reply

    monkeypatch.setattr(airnow, "fetch_local_day", fetch_local_day)
    sites = iter(["040133002", "040131004", SITE])
    with ExitStack() as stack:
        fetch = job._real_fetch(_settings(), stack, sites)
        assert fetch(TARGET) is reply
        assert fetch(date(2026, 12, 11)) is reply
        made = client()
        assert calls == [
            (made, TARGET, TOKYO, ("040133002", "040131004", SITE)),
            (made, date(2026, 12, 11), TOKYO, ("040133002", "040131004", SITE)),
        ], "the monitors are read once, so a second day still gets all of them"
        _check_client(made, stack)


def test_the_cams_fetch_asks_for_the_sites_live_days_in_the_citys_zone(
    monkeypatch: pytest.MonkeyPatch, client: Callable[[], FakeClient]
) -> None:
    calls: list[tuple[Any, cams.CamsQuery, Callable[[], datetime]]] = []

    def fetch_live(made: Any, query: cams.CamsQuery, *, now: Callable[[], datetime]) -> str:
        calls.append((made, query, now))
        return "cams"

    monkeypatch.setattr(cams, "fetch_live", fetch_live)
    with ExitStack() as stack:
        fetch = job._real_cams(_settings(), stack, _now)
        assert fetch(SITE, TARGET) == "cams"
        [(made, query, now)] = calls
        assert made is client()
        assert query == cams.CamsQuery.live_for(SITE, TARGET, TOKYO)
        assert (query.site, query.start, query.end) == (SITE, date(2026, 12, 9), TARGET), (
            "Tokyo's 12-10 runs from 15:00 UTC on 12-09 to 14:59 UTC on 12-10"
        )
        assert now is _now
        _check_client(made, stack)


def test_the_gfs_fetch_asks_for_the_target_day_and_the_next(
    monkeypatch: pytest.MonkeyPatch, client: Callable[[], FakeClient]
) -> None:
    calls: list[tuple[Any, openmeteo.Query, Callable[[], datetime]]] = []

    def fetch_live(made: Any, query: openmeteo.Query, *, now: Callable[[], datetime]) -> str:
        calls.append((made, query, now))
        return "gfs"

    monkeypatch.setattr(openmeteo, "fetch_live", fetch_live)
    with ExitStack() as stack:
        fetch = job._real_gfs(stack, _now)
        assert fetch(SITE, TARGET) == "gfs"
        [(made, query, now)] = calls
        assert made is client()
        assert query == openmeteo.Query.for_site(
            openmeteo.Source.GFS_LIVE, SITE, TARGET, date(2026, 12, 11)
        )
        assert (query.source, query.site, query.start, query.end) == (
            openmeteo.Source.GFS_LIVE,
            SITE,
            TARGET,
            date(2026, 12, 11),
        )
        assert now is _now
        _check_client(made, stack)

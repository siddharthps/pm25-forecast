"""The scheduled run passes no edges, so the job builds each real one itself (#350).

Every other job test injects its fakes, so the branch the scheduled run takes, "none given:
build the real one", went untested: a swapped condition would hand `S3Store` no client in every
real run. Here each builder is swapped for a recorder that returns the usual fake, so nothing
leaves the machine; moto stands in for both buckets.
"""

from contextlib import ExitStack
from typing import Any

import pytest

from airwatch.config import Settings
from airwatch.forecast import job as job_module
from airwatch.forecast.job import daily_job
from tests.unit.forecast.fakes import (
    ISSUE_AT,
    PRIVATE,
    PUBLIC,
    SITES,
    CamsFetcher,
    FakeServed,
    GfsFetcher,
    HistoryFetcher,
)

RUN = "6d1f3c2a-8b4e-4f0a-9c7d-2e5b1a0f9e33"
NOW = ISSUE_AT


def _settings() -> Settings:
    return Settings(_env_file=None, data_bucket=PRIVATE, public_bucket=PUBLIC)


def _now() -> Any:
    return NOW


def test_with_no_edge_given_the_job_builds_each_real_one_once_from_its_context(
    s3: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings()
    airnow, cams, gfs = HistoryFetcher(), CamsFetcher(), GfsFetcher()
    calls: list[tuple[Any, ...]] = []

    def real_s3(given: Settings) -> Any:
        calls.append(("s3", given))
        return s3

    def real_fetch(given: Settings, stack: ExitStack, sites: Any) -> Any:
        calls.append(("airnow", given, stack, sites))
        return airnow

    def real_cams(given: Settings, stack: ExitStack, now: Any) -> Any:
        calls.append(("cams", given, stack, now))
        return cams

    def real_gfs(stack: ExitStack, now: Any) -> Any:
        calls.append(("gfs", stack, now))
        return gfs

    monkeypatch.setattr(job_module, "_real_s3", real_s3)
    monkeypatch.setattr(job_module, "_real_fetch", real_fetch)
    monkeypatch.setattr(job_module, "_real_cams", real_cams)
    monkeypatch.setattr(job_module, "_real_gfs", real_gfs)

    outcome = daily_job(
        settings,
        run_id=RUN,
        scheduled_start=ISSUE_AT,
        publish=True,
        now=_now,
        sites=SITES,
        serve=lambda _: FakeServed(),
    )

    assert outcome.run.status == "recorded"
    assert [c[0] for c in calls] == ["s3", "airnow", "cams", "gfs"]
    (_, s3_settings), (_, fetch_settings, stack, sites) = calls[0], calls[1]
    (_, cams_settings, cams_stack, cams_now), (_, gfs_stack, gfs_now) = calls[2], calls[3]
    assert s3_settings is settings
    assert fetch_settings is settings
    assert cams_settings is settings
    assert isinstance(stack, ExitStack)
    assert cams_stack is stack
    assert gfs_stack is stack
    assert sites == SITES
    assert cams_now is _now
    assert gfs_now is _now
    assert cams.calls
    assert gfs.calls
    assert airnow.days


def _refuse(*_: Any) -> Any:
    raise AssertionError("a real edge was built although its fake was given")


def test_with_every_edge_given_the_job_builds_no_real_one(
    s3: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    for builder in ("_real_s3", "_real_fetch", "_real_cams", "_real_gfs"):
        monkeypatch.setattr(job_module, builder, _refuse)

    outcome = daily_job(
        _settings(),
        run_id=RUN,
        scheduled_start=ISSUE_AT,
        publish=True,
        s3=s3,
        fetch_day=HistoryFetcher(),
        fetch_cams=CamsFetcher(),
        fetch_weather=GfsFetcher(),
        now=_now,
        sites=SITES,
        serve=lambda _: FakeServed(),
    )

    assert outcome.run.status == "recorded"

"""The drift check's command line and stores (#335): `python -m airwatch.monitoring.drift_job`.

- A manual run never writes: it has no publish flag, and always passes `publish=False`.
- It files no compute minutes (no run id), and passes on the day and the report path given.
- `_real_stores` returns the private bucket first and the public one second, never swapped.

`drift_job` is swapped for a recorder; moto stands in for S3 (tests/unit/edges.py).
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from airwatch import logutil
from airwatch.monitoring import drift_job
from tests.unit.edges import (
    PRIVATE_BUCKET,
    PROFILE,
    PUBLIC_BUCKET,
    REGION,
    FakeAws,
    fake_aws,
    frozen_datetime,
    settings,
    use_settings,
)

NOW = datetime(2026, 12, 15, 13, tzinfo=UTC)
CHOSEN = settings()


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, dict[str, Any]]]:
    made: list[tuple[Any, dict[str, Any]]] = []
    monkeypatch.setattr(logutil, "configure", lambda: None)
    monkeypatch.setattr(drift_job, "datetime", frozen_datetime(NOW))
    use_settings(monkeypatch, CHOSEN)
    monkeypatch.setattr(drift_job, "drift_job", lambda s, **kw: made.append((s, kw)))
    return made


@pytest.fixture
def aws(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeAws]:
    with fake_aws(monkeypatch) as fake:
        yield fake


def test_a_manual_run_never_writes(calls: list[tuple[Any, dict[str, Any]]]) -> None:
    assert drift_job.main([]) == 0
    assert calls == [
        (
            CHOSEN,
            {
                "run_id": None,
                "scheduled_start": NOW,
                "publish": False,
                "run_day": None,
                "html_path": None,
            },
        )
    ]


def test_a_manual_run_passes_on_its_day_and_report_path(
    calls: list[tuple[Any, dict[str, Any]]],
) -> None:
    html = Path("data/reports/drift/check.html")
    drift_job.main(["--run-day", "2026-12-07", "--html", html.as_posix()])
    [(_, kwargs)] = calls
    assert kwargs["run_day"] == date(2026, 12, 7)
    assert kwargs["html_path"] == html
    assert kwargs["publish"] is False


def test_a_manual_run_has_no_publish_flag(
    calls: list[tuple[Any, dict[str, Any]]], capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as stopped:
        drift_job.main(["--publish"])
    assert stopped.value.code == 2
    assert "unrecognized arguments: --publish" in capsys.readouterr().err
    assert calls == []


def test_the_real_stores_are_private_then_public(aws: FakeAws) -> None:
    private, public = drift_job._real_stores(settings())
    private.put("marker", b"private")
    public.put("marker", b"public")
    assert aws.objects(PRIVATE_BUCKET) == {"marker": b"private"}
    assert aws.objects(PUBLIC_BUCKET) == {"marker": b"public"}
    assert aws.sessions == [{"profile_name": PROFILE, "region_name": REGION}]

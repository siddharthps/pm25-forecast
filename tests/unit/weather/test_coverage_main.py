"""The weather download check's command line (#335): `python -m airwatch.weather.coverage`.

- A report that fails exits 1, and one that passes exits 0; both are saved first.
- The report goes to `coverage-<today>.json` and `.md`, today taken on the UTC clock: the
  frozen 03:00 UTC is still yesterday in Chicago, and no real day, so neither clock passes.
- The store read is the private bucket.

`check_store` and `render_markdown` are swapped for recorders; moto stands in for S3.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from airwatch.observations.sites import TRAINING_SITES
from airwatch.weather import coverage
from tests.unit.edges import (
    PRIVATE_BUCKET,
    PROFILE,
    PUBLIC_BUCKET,
    REGION,
    FakeAws,
    fake_aws,
    frozen_datetime,
    settings,
)

NOW = datetime(2030, 1, 2, 3, tzinfo=UTC)


def _report(*, passed: bool) -> dict[str, Any]:
    return {
        "today": "2030-01-02",
        "parts": {"era5/a": {"gaps": [1, 2]}, "gfs/b": {"gaps": [3]}},
        "failures": [] if passed else ["era5/a"],
        "passed": passed,
    }


@pytest.fixture
def check(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Iterator[tuple[Callable[[dict[str, Any]], list[tuple[Any, ...]]], FakeAws]]:
    monkeypatch.setattr(coverage, "configure", lambda: None)
    monkeypatch.setattr(coverage, "get_settings", settings)
    monkeypatch.setattr(coverage, "datetime", frozen_datetime(NOW))
    monkeypatch.setattr(coverage, "REPORT_DIR", tmp_path / "weather")
    monkeypatch.setattr(coverage, "render_markdown", lambda report: f"# {report['today']}\n")

    def install(report: dict[str, Any]) -> list[tuple[Any, ...]]:
        asked: list[tuple[Any, ...]] = []

        def check_store(store: Any, sites: Any, *, today: date) -> dict[str, Any]:
            asked.append((sites, today))
            store.put("marker", b"private")
            return report

        monkeypatch.setattr(coverage, "check_store", check_store)
        return asked

    with fake_aws(monkeypatch) as fake:
        yield install, fake


def test_a_failed_check_exits_1_after_saving_its_report(
    check: tuple[Callable[..., list[Any]], FakeAws], tmp_path: Path
) -> None:
    install, _ = check
    report = _report(passed=False)
    install(report)
    assert coverage.main() == 1
    saved = tmp_path / "weather" / "coverage-2030-01-02"
    assert json.loads(saved.with_suffix(".json").read_text(encoding="utf-8")) == report
    assert saved.with_suffix(".md").read_text(encoding="utf-8") == "# 2030-01-02\n"


def test_a_passed_check_exits_0_and_logs_its_counts(
    check: tuple[Callable[..., list[Any]], FakeAws],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    install, _ = check
    install(_report(passed=True))
    with caplog.at_level(logging.INFO, logger=coverage.log.name):
        assert coverage.main() == 0
    stem = tmp_path / "weather" / "coverage-2030-01-02"
    assert [r.getMessage() for r in caplog.records] == [
        f"2 part(s) checked, 0 failure(s), 3 gap(s); report {stem}.md"
    ]


def test_the_check_reads_the_private_bucket_for_today_in_utc(
    check: tuple[Callable[..., list[Any]], FakeAws],
) -> None:
    install, aws = check
    asked = install(_report(passed=True))
    coverage.main()
    assert asked == [(TRAINING_SITES, date(2030, 1, 2))]
    assert aws.objects(PRIVATE_BUCKET) == {"marker": b"private"}
    assert aws.objects(PUBLIC_BUCKET) == {}
    assert aws.sessions == [{"profile_name": PROFILE, "region_name": REGION}]

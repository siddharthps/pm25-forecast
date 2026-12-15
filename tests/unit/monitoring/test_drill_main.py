"""The drill's command line and its store (#335): `python -m airwatch.monitoring.drill`.

- A run writes nothing unless `--apply`; with it, one flag lands in the private bucket only.
- A second drill for the same day writes nothing more and says so.
- The default day is today in Chicago, not in UTC: at 03:00 UTC it is still yesterday there.
- `_real_store` opens the private bucket with the settings' profile and region.

The real `write` runs against moto (tests/unit/edges.py); the clock is frozen.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import UTC, date, datetime

import pytest

from airwatch import logutil
from airwatch.monitoring import drill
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

NOW = datetime(2026, 12, 15, 3, tzinfo=UTC)
CHICAGO_DAY = date(2026, 12, 14)
DAY = date(2026, 12, 9)


@pytest.fixture
def aws(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeAws]:
    monkeypatch.setattr(logutil, "configure", lambda: None)
    monkeypatch.setattr(drill, "datetime", frozen_datetime(NOW))
    use_settings(monkeypatch, settings())
    with fake_aws(monkeypatch) as fake:
        yield fake


def _expected_body(day: date) -> bytes:
    class Nowhere:
        def get(self, _key: str) -> None:
            return None

    return drill.write(Nowhere(), run_day=day, written_at=NOW, apply=False).body  # type: ignore[arg-type]


def test_the_real_store_is_the_private_bucket(aws: FakeAws) -> None:
    drill._real_store(settings()).put("marker", b"private")
    assert aws.objects(PRIVATE_BUCKET) == {"marker": b"private"}
    assert aws.objects(PUBLIC_BUCKET) == {}
    assert aws.sessions == [{"profile_name": PROFILE, "region_name": REGION}]


def test_a_run_writes_nothing_unless_apply(aws: FakeAws, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger=drill.log.name):
        assert drill.main(["--run-day", DAY.isoformat()]) == 0
    assert aws.objects(PRIVATE_BUCKET) == {}
    assert aws.objects(PUBLIC_BUCKET) == {}
    assert [r.getMessage() for r in caplog.records] == [
        f"drill (dry run): would write {drill.key(DAY)}:\n{_expected_body(DAY).decode()}"
    ]


def test_apply_writes_one_flag_to_the_private_bucket(
    aws: FakeAws, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger=drill.log.name):
        assert drill.main(["--run-day", DAY.isoformat(), "--apply"]) == 0
    assert aws.objects(PRIVATE_BUCKET) == {drill.key(DAY): _expected_body(DAY)}
    assert aws.objects(PUBLIC_BUCKET) == {}
    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (logging.INFO, f"drill: wrote {drill.key(DAY)}; the watchdog's next check relays it")
    ]


def test_a_second_drill_for_the_day_writes_nothing_more(
    aws: FakeAws, caplog: pytest.LogCaptureFixture
) -> None:
    drill.main(["--run-day", DAY.isoformat(), "--apply"])
    first = aws.objects(PRIVATE_BUCKET)
    caplog.clear()
    with caplog.at_level(logging.INFO, logger=drill.log.name):
        assert drill.main(["--run-day", DAY.isoformat(), "--apply"]) == 0
    assert aws.objects(PRIVATE_BUCKET) == first
    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (
            logging.WARNING,
            f"drill: {drill.key(DAY)} already exists; pick another --run-day for a new drill",
        )
    ]


def test_the_default_day_is_today_in_chicago(aws: FakeAws) -> None:
    drill.main(["--apply"])
    assert list(aws.objects(PRIVATE_BUCKET)) == [drill.key(CHICAGO_DAY)]

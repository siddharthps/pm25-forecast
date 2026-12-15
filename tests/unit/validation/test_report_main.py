"""The data-quality report's command line (#335): `python -m airwatch.validation.report`.

- With `--source all`, the run exits 1 if either source fails and 0 only when both pass.
- A missing or unknown `--source` is refused (exit 2), so a run never checks nothing and passes.
- `--source aqs` checks only the AQS history in the private bucket; `--source airnow` checks
  only one AirNow day and starts no AWS session.
- The reference is fetched once, with the AQS credentials, and both checks get it.
- The AirNow day defaults to yesterday in the city's zone, not in UTC; `--day` wins.
- The run's clock is UTC to the second, and the report folder defaults to `REPORT_DIR`.

The three outside calls are swapped for recorders; moto stands in for S3, a fake for httpx.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from airwatch.observations.sites import TRAINING_SITES
from airwatch.validation import report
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
)

NOW = datetime(2026, 12, 15, 16, 0, 0, 123456, tzinfo=UTC)
TOKYO_YESTERDAY = date(2026, 12, 15)
REFERENCE = object()
CREDENTIALS = {"email": "someone@example.com", "key": "not-a-real-key"}


@dataclass
class Result:
    passed: bool


class Calls:
    def __init__(self, *, aqs: bool, airnow: bool) -> None:
        self.passed = {"aqs": aqs, "airnow": airnow}
        self.reference: list[tuple[Any, ...]] = []
        self.aqs: list[dict[str, Any]] = []
        self.airnow: list[tuple[Any, date, dict[str, Any]]] = []

    def fetch_reference(self, client: Any, credentials: Any, sites: Any, **kw: Any) -> Any:
        self.reference.append((client, credentials, sites, kw))
        return REFERENCE

    def validate_aqs_bulk(self, store: Any, **kw: Any) -> Result:
        store.put("marker", b"private")
        self.aqs.append(kw)
        return Result(self.passed["aqs"])

    def validate_airnow_day(self, client: Any, day: date, **kw: Any) -> Result:
        self.airnow.append((client, day, kw))
        return Result(self.passed["airnow"])


@pytest.fixture
def run(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[tuple[Callable[..., Calls], FakeAws]]:
    fake_httpx(monkeypatch)
    monkeypatch.setattr(report, "configure", lambda: None)
    chosen = settings(aqs_email=CREDENTIALS["email"], aqs_api_key=CREDENTIALS["key"])
    monkeypatch.setattr(report, "get_settings", lambda: chosen)
    monkeypatch.setattr(report, "datetime", frozen_datetime(NOW))

    def install(*, aqs: bool = True, airnow: bool = True) -> Calls:
        calls = Calls(aqs=aqs, airnow=airnow)
        for name in ("fetch_reference", "validate_aqs_bulk", "validate_airnow_day"):
            monkeypatch.setattr(report, name, getattr(calls, name))
        return calls

    with fake_aws(monkeypatch) as fake:
        yield install, fake


@pytest.mark.parametrize(
    ("aqs", "airnow", "code"),
    [
        pytest.param(True, True, 0, id="both-pass"),
        pytest.param(False, True, 1, id="aqs-fails"),
        pytest.param(True, False, 1, id="airnow-fails"),
        pytest.param(False, False, 1, id="both-fail"),
    ],
)
def test_all_exits_1_if_either_source_fails(
    run: tuple[Callable[..., Calls], FakeAws], aqs: bool, airnow: bool, code: int
) -> None:
    install, _ = run
    calls = install(aqs=aqs, airnow=airnow)
    assert report.main(["--source", "all"]) == code
    assert (len(calls.aqs), len(calls.airnow)) == (1, 1)


@pytest.mark.parametrize(("aqs", "code"), [(True, 0), (False, 1)])
def test_aqs_alone_reads_the_private_bucket_only(
    run: tuple[Callable[..., Calls], FakeAws], aqs: bool, code: int
) -> None:
    install, aws = run
    calls = install(aqs=aqs, airnow=False)
    assert report.main(["--source", "aqs"]) == code
    assert calls.airnow == []
    assert aws.objects(PRIVATE_BUCKET) == {"marker": b"private"}
    assert aws.objects(PUBLIC_BUCKET) == {}
    assert aws.sessions == [{"profile_name": PROFILE, "region_name": REGION}]


@pytest.mark.parametrize(("airnow", "code"), [(True, 0), (False, 1)])
def test_airnow_alone_starts_no_aws_session(
    run: tuple[Callable[..., Calls], FakeAws], airnow: bool, code: int
) -> None:
    install, aws = run
    calls = install(aqs=False, airnow=airnow)
    assert report.main(["--source", "airnow"]) == code
    assert calls.aqs == []
    assert aws.sessions == []


def test_the_reference_is_fetched_once_and_given_to_both(
    run: tuple[Callable[..., Calls], FakeAws],
) -> None:
    install, _ = run
    calls = install()
    report.main(["--source", "all"])
    [client] = FakeClient.made
    assert client.kwargs == {"timeout": 60}
    assert client.closed
    assert calls.reference == [(client, CREDENTIALS, TRAINING_SITES, {"city_cbsa": "38060"})]
    assert calls.aqs[0]["reference"] is REFERENCE
    assert calls.airnow[0][2]["reference"] is REFERENCE
    assert calls.airnow[0][0] is client


def test_each_check_gets_the_zone_monitors_clock_and_folder(
    run: tuple[Callable[..., Calls], FakeAws],
) -> None:
    install, _ = run
    calls = install()
    report.main(["--source", "all"])
    expected = {
        "tz": TOKYO,
        "sites": TRAINING_SITES,
        "now": NOW.replace(microsecond=0),
        "out_dir": report.REPORT_DIR,
        "reference": REFERENCE,
    }
    assert calls.aqs == [expected]
    assert calls.airnow[0][2] == expected


def test_the_airnow_day_defaults_to_yesterday_in_the_city(
    run: tuple[Callable[..., Calls], FakeAws],
) -> None:
    install, _ = run
    calls = install()
    report.main(["--source", "airnow"])
    assert calls.airnow[0][1] == TOKYO_YESTERDAY


def test_a_given_day_and_folder_win(
    run: tuple[Callable[..., Calls], FakeAws], tmp_path: Path
) -> None:
    install, _ = run
    calls = install()
    report.main(["--source", "all", "--day", "2026-12-01", "--out", str(tmp_path)])
    assert calls.airnow[0][1] == date(2026, 12, 1)
    assert calls.aqs[0]["out_dir"] == tmp_path
    assert calls.airnow[0][2]["out_dir"] == tmp_path


@pytest.mark.parametrize(
    ("argv", "reason"),
    [
        pytest.param([], "the following arguments are required: --source", id="no-source"),
        pytest.param(["--source", "every"], "invalid choice: 'every'", id="unknown-source"),
    ],
)
def test_a_missing_or_unknown_source_is_refused(
    run: tuple[Callable[..., Calls], FakeAws],
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
    reason: str,
) -> None:
    install, _ = run
    calls = install()
    with pytest.raises(SystemExit) as stopped:
        report.main(argv)
    assert stopped.value.code == 2
    assert reason in capsys.readouterr().err
    assert (calls.reference, calls.aqs, calls.airnow) == ([], [], [])

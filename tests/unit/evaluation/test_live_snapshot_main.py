"""The live snapshot's command line and store (#366; D-110, D-114).

- `--as-of` is required; the headline comes from `results.json`; a refusal exits 1 and writes
  nothing; success exits 0.
- `_private_store` reads the private bucket, never the public one.
- The loader refuses a file whose `forecast_date` differs from its key's.

moto stands in for S3 (tests/unit/edges.py).
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest

from airwatch import logutil
from airwatch.errors import ReportableError
from airwatch.evaluation import live_snapshot, results
from airwatch.forecast.record import score_key
from airwatch.training import climatology_table
from tests.unit.edges import (
    PRIVATE_BUCKET,
    PROFILE,
    PUBLIC_BUCKET,
    REGION,
    FakeAws,
    fake_aws,
    settings,
    use_settings,
)
from tests.unit.evaluation.test_live_snapshot import AS_OF, LAUNCH, MODEL, private_store, window
from tests.unit.evaluation.test_results import make_reports
from tests.unit.forecast.fakes import MemoryStore
from tests.unit.forecast.test_track import TABLE, day


@pytest.fixture
def aws(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeAws]:
    with fake_aws(monkeypatch) as fake:
        yield fake


def test_the_store_is_the_private_bucket(aws: FakeAws) -> None:
    store = live_snapshot._private_store(settings())
    store.put("marker", b"private")
    assert aws.objects(PRIVATE_BUCKET) == {"marker": b"private"}
    assert aws.objects(PUBLIC_BUCKET) == {}
    assert aws.sessions == [{"profile_name": PROFILE, "region_name": REGION}]


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(logutil, "configure", lambda: None)
    use_settings(monkeypatch, settings())
    monkeypatch.setattr(climatology_table, "load", lambda: TABLE)
    return tmp_path


def _use_store(monkeypatch: pytest.MonkeyPatch, store: MemoryStore) -> list[object]:
    seen: list[object] = []

    def chosen(s: object) -> MemoryStore:
        seen.append(s)
        return store

    monkeypatch.setattr(live_snapshot, "_private_store", chosen)
    return seen


def _results_with_headline(headline: str) -> Path:
    """`data/reports/` and `results/` under the working folder, as the command reads them."""
    out = results.RESULTS_DIR
    results.write(results.build(make_reports(results.REPORTS)), out)
    disk = json.loads((out / "results.json").read_bytes())
    disk["headline"]["model"] = headline
    (out / "results.json").write_bytes(results._text(disk))
    return out


def test_main_builds_the_snapshot_for_the_headline_and_exits_0(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = _results_with_headline("tcn")
    seen = _use_store(monkeypatch, private_store(window()))
    assert live_snapshot.main(["--as-of", AS_OF.isoformat()]) == 0
    assert seen == [settings()]
    assert (project / results.REPORTS / results.LIVE_REPORT).is_file()
    assert json.loads((out / "chart_live.json").read_bytes())["as_of"] == AS_OF.isoformat()
    live = json.loads((out / "results.json").read_bytes())["live"]
    assert (live["as_of"], live["model"]["first_day"]) == (AS_OF.isoformat(), day(LAUNCH))


def test_main_refuses_with_exit_1_and_writes_nothing(
    project: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    out = _results_with_headline("lstm")
    _use_store(monkeypatch, private_store(window()))
    before = (out / "results.json").read_bytes()
    assert live_snapshot.main(["--as-of", AS_OF.isoformat()]) == 1
    assert caplog.messages == [
        f"live snapshot not written: live snapshot: no record issued by lstm up to {AS_OF}"
    ]
    assert (out / "results.json").read_bytes() == before
    assert not (out / "chart_live.json").exists()
    assert not (project / results.REPORTS / "live").exists()


@pytest.mark.usefixtures("project")
def test_main_without_results_exits_1(caplog: pytest.LogCaptureFixture) -> None:
    assert live_snapshot.main(["--as-of", AS_OF.isoformat()]) == 1
    assert caplog.messages == [
        "live snapshot not written: results.json missing: run the results first"
    ]


@pytest.mark.usefixtures("project")
def test_main_needs_an_as_of_date(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stopped:
        live_snapshot.main([])
    assert stopped.value.code == 2
    assert "the following arguments are required: --as-of" in capsys.readouterr().err


def test_load_refuses_a_file_filed_under_another_day() -> None:
    store = private_store(window())
    moved = json.loads(store.get(score_key(AS_OF)) or b"{}")
    moved["forecast_date"] = day(0)
    store.put(score_key(AS_OF), json.dumps(moved).encode())
    with pytest.raises(
        ReportableError,
        match=rf"^live snapshot: reports/scores/forecast_date={AS_OF}/score\.json holds {day(0)}$",
    ):
        live_snapshot.load(store, AS_OF)


def test_load_skips_a_key_listed_but_gone_and_reads_on() -> None:
    gone = date.fromisoformat(day(LAUNCH))

    class Vanishing(MemoryStore):
        def get(self, key: str) -> bytes | None:
            return None if key == score_key(gone) else super().get(key)

    store = Vanishing()
    store.objects.update(private_store(window()).objects)
    scores, _, _ = live_snapshot.load(store, AS_OF)
    assert [s["forecast_date"] for s in scores] == [
        day(k) for k in range(LAUNCH + MODEL) if k != LAUNCH
    ]

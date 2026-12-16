"""T27's command line (#33; D-112): `python -m airwatch.training.final_test`.

- One mode, exactly: `--proof` or `--test-read-2025`; `--retry-after-crash` only with the read.
- The read refuses a working tree with uncommitted changes (the marker names the commit that
  ran) and, before the freeze, stops at the flag and clock check: no loader runs, no marker.
- The proof writes its report (2024's numbers beside CV's, the GFS table's and the bootstrap's
  verdicts) under `data/reports/test_proof/`, and exits 0 only when every part holds.

The bucket is moto behind a recorded session; the clock is frozen; the loaders are traps that
fail the test if the run reaches them.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from airwatch import logutil
from airwatch.evaluation.year_score import Check
from airwatch.training import final_test
from airwatch.training.final_test import ProofResult, main
from tests.unit.edges import FakeAws, fake_aws, frozen_datetime, settings, use_settings


@pytest.fixture
def aws(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeAws]:
    monkeypatch.setattr(logutil, "configure", lambda: None)
    use_settings(monkeypatch, settings())
    with fake_aws(monkeypatch) as fake:
        yield fake


def _trap(name: str) -> Any:
    def trap(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError(f"{name} ran")

    return trap


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["--proof", "--test-read-2025"],
        ["--proof", "--retry-after-crash", "D-113"],
        ["--retry-after-crash", "D-113"],
    ],
)
def test_one_mode_exactly(aws: FakeAws, argv: list[str]) -> None:
    with pytest.raises(SystemExit) as stopped:
        main(argv)
    assert stopped.value.code == 2
    assert aws.sessions == []


def test_a_dirty_tree_stops_the_read_before_anything(
    aws: FakeAws, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(
        final_test, "_git", lambda *args: " M src/x.py\n" if args[0] == "status" else "abc\n"
    )
    monkeypatch.setattr(final_test, "read_once", _trap("read_once"))
    assert main(["--test-read-2025"]) == 1
    assert "the working tree has uncommitted changes" in caplog.text
    assert aws.objects("test-private-bucket") == {}


def test_before_the_freeze_the_read_stops_at_the_clock(
    aws: FakeAws, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(final_test, "_git", lambda *args: "" if args[0] == "status" else "abc\n")
    monkeypatch.setattr(final_test, "datetime", frozen_datetime(datetime(2026, 12, 20, tzinfo=UTC)))
    monkeypatch.setattr(final_test, "read_once", _trap("read_once"))
    assert main(["--test-read-2025"]) == 1
    assert "the freeze opens on 2026-12-23 in America/Chicago (D-014)" in caplog.text
    assert aws.objects("test-private-bucket") == {}


def _result(*, same: bool) -> ProofResult:
    checks = [Check("tcn", "main", 10, 10, 1.25, 1.25 if same else 1.5, same=same)]
    return ProofResult(checks=checks, gfs_same=True, repeats=True)


@pytest.mark.parametrize(("same", "code"), [(True, 0), (False, 1)])
def test_the_proof_writes_its_report_and_exits_on_its_verdict(
    aws: FakeAws,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    same: bool,
    code: int,
) -> None:
    del aws
    monkeypatch.setattr(final_test, "PROOF_DIR", tmp_path / "test_proof")
    monkeypatch.setattr(final_test, "_headline", lambda: "tcn")
    monkeypatch.setattr(final_test, "prove", lambda _proof: _result(same=same))
    assert main(["--proof"]) == code
    report = json.loads((tmp_path / "test_proof" / "proof-2024.json").read_text(encoding="utf-8"))
    assert report == {
        "year": 2024,
        "ok": same,
        "gfs_same": True,
        "repeats": True,
        "checks": [
            {
                "forecaster": "tcn",
                "rows": "main",
                "n": 10,
                "cv_n": 10,
                "mae": 1.25,
                "cv_mae": 1.25 if same else 1.5,
                "same": same,
            }
        ],
    }
    text = (tmp_path / "test_proof" / "proof-2024.md").read_text(encoding="utf-8")
    assert text.startswith("# T27's proof on 2024 (D-112)\n")
    assert ("| tcn | main | 10 | 10 | 1.250000 | 1.250000 | same |" in text) is same

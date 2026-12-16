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
import subprocess
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from airwatch import logutil
from airwatch.errors import ReportableError
from airwatch.evaluation.year_score import Check
from airwatch.storage import S3Store
from airwatch.training import final_test
from airwatch.training.final_test import Ask, ProofResult, main
from tests.unit.edges import (
    PRIVATE_BUCKET,
    PROFILE,
    REGION,
    TOKYO,
    FakeAws,
    fake_aws,
    frozen_datetime,
    settings,
    use_settings,
)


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
    monkeypatch.setattr(final_test, "PROOF_DIR", tmp_path / "test_proof")
    monkeypatch.setattr(final_test, "_headline", lambda: "tcn")
    edges = _swap(monkeypatch, final_test, "_proof_edges")
    monkeypatch.setattr(final_test, "prove", lambda _proof: _result(same=same))
    assert main(["--proof"]) == code
    assert aws.sessions == [{"profile_name": PROFILE, "region_name": REGION}]
    [((store, tz), _)] = edges.calls
    assert (store._s3, store._bucket, tz) == (aws.client, PRIVATE_BUCKET, TOKYO)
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
    assert ("| tcn | main | 10 | 10 | 1.250000 | 1.500000 | DIFFERENT |" in text) is not same


class Recorder:
    """Stands in for one loader: records its arguments and returns its own name."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append((args, kwargs))
        return self.name


def _swap(monkeypatch: pytest.MonkeyPatch, module: Any, name: str) -> Recorder:
    recorder = Recorder(name)
    monkeypatch.setattr(module, name, recorder)
    return recorder


def test_the_read_edges_forward_each_loader(monkeypatch: pytest.MonkeyPatch) -> None:
    from airwatch.evaluation import results  # noqa: PLC0415
    from airwatch.features import issued  # noqa: PLC0415
    from airwatch.forecast import pointer  # noqa: PLC0415
    from airwatch.observations.sites import TRAINING_SITES  # noqa: PLC0415
    from airwatch.training import run_cv, sequence  # noqa: PLC0415

    years = _swap(monkeypatch, issued, "year_inputs")
    labels = _swap(monkeypatch, run_cv, "load_labels")
    loaded = _swap(monkeypatch, sequence, "load_model_file")

    def promoted(given: object, *, required: bool) -> tuple[object, bytes]:
        assert given is store
        assert required is True
        return given, b"promoted"

    monkeypatch.setattr(pointer, "load_model", promoted)
    store, tz = object(), object()
    run = final_test._read_edges(store, tz, "abc")  # type: ignore[arg-type]
    assert (run.store, run.commit, run.results_dir) == (store, "abc", results.RESULTS_DIR)
    assert run.build is results.build
    assert run.decisions.startswith("# Decisions")
    assert run.now().tzinfo is UTC
    model: object = run.model()
    assert model == "load_model_file"
    assert loaded.calls == [((b"promoted",), {})]
    assert run.dev_labels() == "load_labels"
    assert labels.calls == [((store, tz), {})]
    key = object()
    inputs: object = run.year_inputs(key)  # type: ignore[arg-type]
    assert inputs == "year_inputs"
    assert years.calls == [((store, TRAINING_SITES, tz, 2025), {"key": key})]


def test_the_read_edges_refuse_a_missing_promoted_model(monkeypatch: pytest.MonkeyPatch) -> None:
    from airwatch.forecast import pointer  # noqa: PLC0415

    def none(_store: object, *, required: bool) -> None:
        assert required is True

    monkeypatch.setattr(pointer, "load_model", none)
    run = final_test._read_edges(object(), object(), "abc")  # type: ignore[arg-type]
    with pytest.raises(ReportableError, match=r"^final_test: no promoted model$"):
        run.model()


def test_the_proof_edges_forward_each_loader(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import pandas as pd  # noqa: PLC0415

    from airwatch.evaluation import results  # noqa: PLC0415
    from airwatch.features import history, issued  # noqa: PLC0415
    from airwatch.observations.sites import TRAINING_SITES  # noqa: PLC0415
    from airwatch.training import final_fit, run_cv, sequence  # noqa: PLC0415

    monkeypatch.setattr(final_test, "_headline", lambda: "tcn")
    monkeypatch.setattr(history, "OUT_DIR", tmp_path / "features")
    monkeypatch.setattr(final_fit, "MODEL_DIR", tmp_path / "models")
    (tmp_path / "features").mkdir()
    (tmp_path / "models").mkdir()
    pd.DataFrame({"a": [1]}).to_parquet(tmp_path / "features" / history.TABLE_NAME)
    pd.DataFrame({"b": [2]}).to_parquet(tmp_path / "features" / history.GFS_TABLE_NAME)
    (tmp_path / "models" / "tcn_fold2024.bin").write_bytes(b"fold file")
    labels = _swap(monkeypatch, run_cv, "load_labels")
    cams = _swap(monkeypatch, run_cv, "load_cams")
    built = _swap(monkeypatch, issued, "issued_features")
    loaded = _swap(monkeypatch, sequence, "load_model_file")
    store, tz = object(), object()
    proof = final_test._proof_edges(store, tz)  # type: ignore[arg-type]
    assert proof.reports == results.REPORTS
    assert proof.dev_table().columns.tolist() == ["a"]
    assert proof.gfs_saved().columns.tolist() == ["b"]
    edges: tuple[object, ...] = (
        proof.dev_labels(),
        proof.dev_cams(),
        proof.model(),
        proof.gfs_built(),
    )
    assert edges == (
        "load_labels",
        "load_cams",
        "load_model_file",
        "issued_features",
    )
    assert labels.calls == [((store, tz), {})]
    assert cams.calls == [((store, TRAINING_SITES, tz), {})]
    assert loaded.calls == [((b"fold file",), {})]
    assert built.calls == [
        ((store, TRAINING_SITES, tz, history.gfs_days()), {"years": range(2024, 2025)})
    ]


def test_past_the_freeze_the_read_runs_on_the_real_edges(
    aws: FakeAws, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO")
    at = datetime(2026, 12, 23, 15, tzinfo=UTC)
    monkeypatch.setattr(final_test, "_git", lambda *args: "" if args[0] == "status" else "abc\n")
    monkeypatch.setattr(final_test, "datetime", frozen_datetime(at))
    edges = _swap(monkeypatch, final_test, "_read_edges")
    read = Recorder("read_once")
    monkeypatch.setattr(final_test, "read_once", lambda run, ask: read(run, ask) and {"year": 2025})
    assert main(["--test-read-2025", "--retry-after-crash", "D-113"]) == 0
    assert aws.sessions == [{"profile_name": PROFILE, "region_name": REGION}]
    [((store, tz, commit), _)] = edges.calls
    assert isinstance(store, S3Store)
    assert (store._s3, store._bucket) == (aws.client, PRIVATE_BUCKET)
    assert (tz, commit) == (TOKYO, "abc")
    assert read.calls == [
        (("_read_edges", Ask(flag=True, retry="D-113", now=at, commit="abc")), {})
    ]
    assert 'the 2025 test is read: {"year": 2025}' in caplog.text


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        [  # noqa: S607  (git from the PATH, as the code under test)
            "git",
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "core.hooksPath=.no-hooks",
            *args,
        ],
        cwd=repo,
        capture_output=True,
        check=True,
        encoding="utf-8",
    )
    return done.stdout


def test_the_commit_comes_from_the_real_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An untracked file is allowed (data/ and scratch files); a changed tracked file is not."""
    _git(tmp_path, "init", "-q")
    (tmp_path / "code.py").write_text("x = 1\n", encoding="utf-8")
    _git(tmp_path, "add", "code.py")
    _git(tmp_path, "commit", "-q", "-m", "one")
    monkeypatch.chdir(tmp_path)
    head = _git(tmp_path, "rev-parse", "HEAD").strip()
    assert final_test._commit() == head
    (tmp_path / "untracked.txt").write_text("y\n", encoding="utf-8")
    assert final_test._commit() == head
    (tmp_path / "code.py").write_text("x = 2\n", encoding="utf-8")
    with pytest.raises(ReportableError, match=r"^final_test: the working tree has uncommitted"):
        final_test._commit()


def test_the_commit_needs_a_git_tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Outside a repository git fails, and so does the read: a marker never names no commit."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    with pytest.raises(subprocess.CalledProcessError):
        final_test._commit()


def test_the_headline_is_final_fits(monkeypatch: pytest.MonkeyPatch) -> None:
    from airwatch.training import final_fit  # noqa: PLC0415

    monkeypatch.setattr(final_fit, "headline_model", lambda: "chosen")
    assert final_test._headline() == "chosen"

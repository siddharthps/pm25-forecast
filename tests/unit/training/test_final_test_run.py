"""T27's run (#33; D-008, D-091, D-106, D-112): every outside edge faked, the bucket on moto.

The order is the rule: the preflight (the model file, D-010's headline, clean outputs) before the
start marker, so a mistake there costs nothing; no 2025 input before `started.json`; every output
written before `finished.json`; a failure at any step after the start leaves `finished.json`
absent and the outputs untouched, so the one retry stays possible. The summary holds counts,
never a score. The proof runs the same scoring on 2024 without the gate or the key.
"""

from __future__ import annotations

import json
import tempfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import boto3
import numpy as np
import pandas as pd
import pytest
from moto import mock_aws

from airwatch.errors import ReportableError
from airwatch.evaluation import charts, results, year_score
from airwatch.evaluation.guard import TestRead
from airwatch.features.issued import YearInputs
from airwatch.storage import S3Store
from airwatch.training import final_test
from airwatch.training.final_test import (
    FINISHED,
    RETRY,
    STARTED,
    Ask,
    GateError,
    Proof,
    Run,
    _train,
    prove,
    read_once,
    year_table,
)
from airwatch.training.models import FEATURES
from tests.unit.evaluation.test_results import make_reports

BUCKET = "test-private-bucket"
SITES = ("04-013-0001", "04-013-0002")
OPEN = datetime(2026, 12, 23, 15, 0, tzinfo=UTC)
COMMIT = "0" * 40


@pytest.fixture
def store() -> Iterator[S3Store]:
    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket=BUCKET)
        yield S3Store(client, BUCKET)


@dataclass
class FakeModel:
    """A served model: the D-1 mean less 0.5, from its own row of the inputs."""

    model: str = "TCN"

    def forecast(self, inputs: pd.DataFrame, rows: pd.DataFrame) -> np.ndarray:
        assert {"monitor", "target_day"} <= set(inputs.columns)
        assert "label" not in inputs.columns
        out: np.ndarray = rows["pm_mean_d1"].to_numpy(float) - 0.5
        return out


def _features(days: list[date]) -> pd.DataFrame:
    """D-062's columns, every one zero but the monitor and the D-1 mean."""
    rows = []
    for d in days:
        for k, s in enumerate(SITES):
            row: dict[str, Any] = dict.fromkeys(FEATURES, 0.0)
            row.update({"site_id": s, "monitor": s, "target_day": d, "pm_mean_d1": 11.0 + k})
            rows.append(row)
    return pd.DataFrame(rows)


def _year(year: int) -> YearInputs:
    lead = [date(year, 1, 1) - timedelta(days=k) for k in range(3, 0, -1)]
    days = [date(year, 1, 1) + timedelta(days=k) for k in range(20)]
    labels = pd.DataFrame(
        [
            {"site_id": s, "target_day": d, "label": 10.0 + k}
            for d in days
            for k, s in enumerate(SITES)
        ]
    ).iloc[1:]
    cams = pd.DataFrame(
        [
            {"site_id": s, "target_day": d, "cams_mean": 12.5 + k}
            for d in days
            for k, s in enumerate(SITES)
        ]
    )
    return YearInputs(features=_features(lead + days), labels=labels, cams=cams)


def _dev_labels() -> pd.DataFrame:
    days = pd.date_range("2024-01-01", "2024-12-31").date
    return pd.DataFrame(
        [
            {"site_id": s, "target_day": d, "label": 10.0 + k}
            for d in days
            for k, s in enumerate(SITES)
        ]
    )


@dataclass
class Log:
    events: list[str]


def _run(store: S3Store, tmp_path: Path, log: Log, **changes: Any) -> Run:
    reports = make_reports(tmp_path / "reports", yearly={"tcn": [1.0] * 6})
    out = tmp_path / "results"
    built = results.build(reports)
    results.write(built, out)
    charts.write_pending(built.results["headline"]["model"], out)

    def year_inputs(key: TestRead) -> YearInputs:
        log.events.append("year_inputs")
        assert type(key) is TestRead
        assert store.get(STARTED) is not None, "a 2025 input was read before the start marker"
        return _year(2025)

    def model() -> FakeModel:
        log.events.append("model")
        return FakeModel()

    def build() -> results.Built:
        log.events.append("build")
        return results.build(reports)

    def dev_labels() -> pd.DataFrame:
        log.events.append("dev_labels")
        return _dev_labels()

    run = Run(
        store=store,
        results_dir=out,
        decisions="## D-113 · 2026-12-24 · Retry of the 2025 test read: a crash (#33)\n",
        commit=COMMIT,
        now=lambda: OPEN,
        build=build,
        model=model,
        dev_labels=dev_labels,
        year_inputs=year_inputs,
        resamples=50,
    )
    return replace(run, **changes)


def _snapshot(out: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(out.iterdir())}


def _fails(step: str) -> Callable[..., Any]:
    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError(step)

    return boom


ASK = Ask(flag=True, retry=None, now=OPEN, commit=COMMIT)


def test_a_run_fills_the_outputs_then_finishes(store: S3Store, tmp_path: Path) -> None:
    log = Log([])
    run = _run(store, tmp_path, log)
    summary = read_once(run, ASK)
    assert log.events == ["build", "model", "dev_labels", "year_inputs"]
    written = json.loads((run.results_dir / "results.json").read_text(encoding="utf-8"))
    assert written["headline"]["test_mae"] == 0.5
    assert written["test_vs"]["persistence"]["verdict"] == "better"
    months = json.loads((run.results_dir / "chart_months.json").read_text(encoding="utf-8"))
    assert months["months"][0]["rows"] == 39
    assert json.loads(store.get(FINISHED) or b"")["commit"] == COMMIT
    assert summary == {
        "year": 2025,
        "headline": "tcn",
        "site_days": 40,
        "unlabelled": 1,
        "no_d1": 0,
        "exam_rows": 39,
        "cams_rows": 39,
        "written": ["chart_bad_air.json", "chart_models.json", "chart_months.json", "results.json"],
    }


def test_the_summary_holds_no_score(store: S3Store, tmp_path: Path) -> None:
    summary = read_once(_run(store, tmp_path, Log([])), ASK)
    numbers = [v for v in summary.values() if isinstance(v, float)]
    assert numbers == []


@pytest.mark.parametrize(
    ("change", "error", "message"),
    [
        (
            {"model": lambda: FakeModel(model="LSTM")},
            ReportableError,
            r"^final_test: the model file is lstm, D-010's headline is tcn$",
        ),
        ({"dev_labels": _fails("dev_labels")}, RuntimeError, r"^dev_labels$"),
        ({"build": _fails("build")}, RuntimeError, r"^build$"),
    ],
)
def test_a_preflight_failure_writes_no_marker(
    store: S3Store,
    tmp_path: Path,
    change: dict[str, Callable[[], Any]],
    error: type[Exception],
    message: str,
) -> None:
    log = Log([])
    run = _run(store, tmp_path, log, **change)
    before = _snapshot(run.results_dir)
    with pytest.raises(RuntimeError, match=message) as stopped:
        read_once(run, ASK)
    assert type(stopped.value) is error
    assert store.list_keys("reports/") == []
    assert _snapshot(run.results_dir) == before
    assert "year_inputs" not in log.events


def test_outputs_already_holding_a_test_value_stop_the_preflight(
    store: S3Store, tmp_path: Path
) -> None:
    run = _run(store, tmp_path, Log([]))
    path = run.results_dir / "chart_bad_air.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["bad_air_days"] = 3
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(
        ReportableError, match=r"^final_test: an output file already holds a test value \(D-008\)$"
    ):
        read_once(run, ASK)
    assert store.list_keys("reports/") == []


@pytest.mark.parametrize("step", ["year_inputs", "model_forecast"])
def test_a_failure_after_the_start_leaves_no_finish_and_no_output(
    store: S3Store, tmp_path: Path, step: str
) -> None:
    run = _run(store, tmp_path, Log([]))
    before = _snapshot(run.results_dir)
    if step == "model_forecast":
        broken = FakeModel()
        broken.forecast = _fails(step)  # type: ignore[method-assign]
        run = replace(run, model=lambda: broken)
    else:
        run = replace(run, year_inputs=_fails(step))
    with pytest.raises(RuntimeError, match=step):
        read_once(run, ASK)
    assert json.loads(store.get(STARTED) or b"")["commit"] == COMMIT
    assert store.get(FINISHED) is None
    assert _snapshot(run.results_dir) == before


def test_a_failure_while_writing_leaves_no_finish(
    store: S3Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = _run(store, tmp_path, Log([]))
    from airwatch.training import final_test as module  # noqa: PLC0415

    monkeypatch.setattr(module, "_publish", _fails("publish"))
    with pytest.raises(RuntimeError, match="publish"):
        read_once(run, ASK)
    assert store.get(FINISHED) is None


def test_a_finished_run_is_never_repeated_and_reads_nothing(store: S3Store, tmp_path: Path) -> None:
    read_once(_run(store, tmp_path / "a", Log([])), ASK)
    log = Log([])
    with pytest.raises(GateError, match=r"^the 2025 test was read already"):
        read_once(_run(store, tmp_path / "b", log), ASK)
    assert "year_inputs" not in log.events


def test_a_retry_after_a_crash_runs_once(store: S3Store, tmp_path: Path) -> None:
    run = _run(store, tmp_path, Log([]))
    with pytest.raises(RuntimeError, match="year_inputs"):
        read_once(replace(run, year_inputs=_fails("year_inputs")), ASK)
    read_once(run, Ask(flag=True, retry="D-113", now=OPEN, commit=COMMIT))
    assert json.loads(store.get(RETRY) or b"")["retry"] == "D-113"
    assert json.loads(store.get(FINISHED) or b"")["commit"] == COMMIT


def test_the_gate_stays_shut_before_the_freeze(store: S3Store, tmp_path: Path) -> None:
    log = Log([])
    early = Ask(flag=True, retry=None, now=datetime(2026, 12, 22, 12, tzinfo=UTC), commit=COMMIT)
    with pytest.raises(GateError, match=r"^the freeze opens on 2026-12-23"):
        read_once(_run(store, tmp_path, log), early)
    assert "year_inputs" not in log.events
    assert store.list_keys("reports/") == []


def _proof(tmp_path: Path, **changes: Any) -> Proof:
    year = _year(2024)
    table = year.features.merge(year.labels, on=["site_id", "target_day"], how="left")
    dev = pd.concat(
        [_features([date(2023, 12, 31) - timedelta(days=k) for k in range(5)]), year.features]
    )
    reports = tmp_path / "proof-reports"
    proof = Proof(
        reports=reports,
        dev_table=lambda: dev,
        dev_labels=_dev_labels_2023_and_2024,
        dev_cams=lambda: year.cams,
        model=FakeModel,
        gfs_built=lambda: table,
        gfs_saved=table.copy,
        resamples=50,
    )
    return replace(proof, **changes)


def _dev_labels_2023_and_2024() -> pd.DataFrame:
    days = pd.date_range("2023-01-01", "2024-12-31").date
    labels = pd.DataFrame(
        [
            {"site_id": s, "target_day": d, "label": 10.0 + k}
            for d in days
            for k, s in enumerate(SITES)
        ]
    )
    jan = pd.to_datetime(labels["target_day"]) == pd.Timestamp("2024-01-01")
    return labels[~(jan & (labels["site_id"] == SITES[0]))]


def _cv_like(proof: Proof, *, nudge: float = 0.0) -> None:
    from airwatch.training.final_test import score_known_year  # noqa: PLC0415

    scored = score_known_year(proof)
    cv = proof.reports / "cv"
    cv.mkdir(parents=True, exist_ok=True)

    def fold(name: str, part: str) -> dict[str, Any]:
        s = scored.scores[part][name]
        return {"fold": 2024, "forecast": name, "n": s["n"], "mae": s["mae"] + nudge}

    (cv / "baselines.json").write_text(
        json.dumps(
            {
                "main": {"folds": [fold("persistence", "main"), fold("climatology", "main")]},
                "cams": {"folds": [fold("cams", "cams_rows")]},
            }
        ),
        encoding="utf-8",
    )
    (cv / "tcn.json").write_text(
        json.dumps(
            {"folds": [fold("tcn", "main")], "cams_rows": {"folds": [fold("tcn", "cams_rows")]}}
        ),
        encoding="utf-8",
    )


def test_the_proof_passes_when_every_part_holds(tmp_path: Path) -> None:
    proof = _proof(tmp_path)
    _cv_like(proof)
    got = prove(proof)
    assert (got.ok, got.gfs_same, got.repeats) == (True, True, True)
    assert [c.same for c in got.checks] == [True] * 5


def test_the_proof_fails_on_a_number_off_cvs(tmp_path: Path) -> None:
    proof = _proof(tmp_path)
    _cv_like(proof, nudge=1e-6)
    got = prove(proof)
    assert not got.ok
    assert not any(c.same for c in got.checks)


def test_the_proof_fails_when_the_gfs_path_differs(tmp_path: Path) -> None:
    proof = _proof(tmp_path)
    _cv_like(proof)
    saved = proof.gfs_saved()
    saved.loc[0, "pm_mean_d1"] = 99.0
    got = prove(replace(proof, gfs_saved=lambda: saved))
    assert (got.ok, got.gfs_same) == (False, False)


def test_the_proof_uses_no_key_and_never_the_test_year(tmp_path: Path) -> None:
    year = _year(2025)
    proof = _proof(tmp_path, dev_table=lambda: year.features)
    with pytest.raises(ReportableError, match=r"^outside_dev_period: 40 target day"):
        prove(proof)


def test_a_site_day_without_a_cams_mean_stays_in_the_table_blank() -> None:
    inputs = _year(2025)
    full = year_table(inputs, 2025)
    table = year_table(replace(inputs, cams=inputs.cams.iloc[1:]), 2025)
    assert len(table) == len(full) == 40
    assert table["cams_mean"].isna().sum() == 1
    assert table["label"].isna().sum() == 1


def test_climatology_reads_the_tables_labelled_monitors_up_to_the_gap_day() -> None:
    table = pd.DataFrame({"site_id": [SITES[0]]})
    labels = pd.DataFrame(
        [
            {"site_id": SITES[0], "target_day": date(2024, 12, 30), "label": 1.0},
            {"site_id": SITES[0], "target_day": date(2024, 12, 31), "label": 2.0},
            {"site_id": SITES[0], "target_day": date(2024, 12, 29), "label": np.nan},
            {"site_id": SITES[1], "target_day": date(2024, 12, 29), "label": 3.0},
        ],
        index=[10, 11, 12, 13],
    )
    assert _train(labels, table, 2025).to_dict("records") == [
        {"site_id": SITES[0], "target_day": date(2024, 12, 30), "label": 1.0}
    ]


def test_a_retry_is_refused_while_an_output_holds_a_test_value(
    store: S3Store, tmp_path: Path
) -> None:
    run = _run(store, tmp_path, Log([]))
    with pytest.raises(RuntimeError, match="year_inputs"):
        read_once(replace(run, year_inputs=_fails("year_inputs")), ASK)
    path = run.results_dir / "chart_bad_air.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["bad_air_days"] = 3
    path.write_text(json.dumps(data), encoding="utf-8")
    log = Log([])
    with pytest.raises(GateError, match=r"^an output file holds a test value"):
        read_once(
            replace(run, year_inputs=_run(store, tmp_path / "b", log).year_inputs),
            replace(ASK, retry="D-113"),
        )
    assert store.get(RETRY) is None
    assert "year_inputs" not in log.events


def test_the_run_and_the_proof_score_with_their_resample_count(
    store: S3Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[int] = []
    real = year_score.score_year

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.append(kwargs["resamples"])
        return real(*args, **kwargs)

    monkeypatch.setattr(final_test, "score_year", spy)
    read_once(_run(store, tmp_path, Log([])), ASK)
    assert seen == [50]
    proof = _proof(tmp_path / "proof")
    _cv_like(proof)
    assert seen == [50, 50]
    prove(proof)
    assert seen == [50, 50, 50, 50]


def test_the_outputs_are_staged_beside_the_results_folder(
    store: S3Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The final move is a rename, atomic only on one drive: the scratch folder sits beside it."""
    made: list[dict[str, Any]] = []
    real = tempfile.mkdtemp

    def recorded(**kwargs: Any) -> str:
        made.append(kwargs)
        return str(real(**kwargs))

    monkeypatch.setattr(tempfile, "mkdtemp", recorded)
    run = _run(store, tmp_path, Log([]))
    read_once(run, ASK)
    assert made == [{"prefix": ".test-read-", "dir": run.results_dir.parent}]
    assert [p.name for p in run.results_dir.parent.iterdir() if p.name.startswith(".")] == []

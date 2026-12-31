"""The final fit's command line (#335): `python -m airwatch.training.final_fit`.

- `--reproduce Y` refits for CV year Y and compares its MAE with the CV report's: exit 0 only
  when they agree to 1e-9 (no relative slack), exit 1 when they differ, and nothing is saved.
- Without it, the headline model is fitted for the final year, its file saved under
  `MODEL_DIR` and logged to MLflow with the private bucket's artifact place; exit 0.
- The labels come from the private bucket, read in the city's zone, joined to every feature day
  (a day with no label row stays); only the features are read; an unlabelled day of the
  reproduced year is left out of its MAE.
- The model folder is made with its parents, and a second run reuses it.

The real fold logic runs on a small table; the model, its file, MLflow and AWS are fakes.
`airwatch.training.tracking` loads MLflow, so a stand-in module holds its two names, both in
`sys.modules` and as the package's attribute: `main` imports it as `from airwatch.training
import tracking`, which reads the attribute first once another test has loaded the real one.
"""

from __future__ import annotations

import json
import logging
import sys
from collections.abc import Callable, Iterator
from datetime import date
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd
import pytest

from airwatch import logutil, training
from airwatch.features import history
from airwatch.training import final_fit, models, run_cv, run_models, sequence
from tests.unit.edges import (
    PRIVATE_BUCKET,
    PROFILE,
    PUBLIC_BUCKET,
    REGION,
    TOKYO,
    FakeAws,
    fake_aws,
    settings,
    use_settings,
)

NAME = "tcn"
YEAR = 2024
DAYS = [date(2023, 6, 1), date(2023, 6, 2), date(2024, 6, 1), date(2024, 6, 2), date(2024, 6, 3)]
LABELS = [10.0, 12.0, 8.0, 9.0, float("nan")]
NO_LABEL_ROW = date(2024, 6, 4)
SETTING = {"hidden": 16}
INNER = pd.DataFrame({"year": [2023], "mae": [1.0]})
DB = Path("data/mlflow/mlflow.db")


class Model:
    def __init__(self, offset: float) -> None:
        self.offset = offset

    def forecast(self, fitted: Any, valid: pd.DataFrame) -> np.ndarray:
        assert fitted == "fitted"
        out: np.ndarray = valid["label"].to_numpy(float) + self.offset
        return out


class Run:
    def __init__(self) -> None:
        self.fits: list[tuple[pd.DataFrame, str, Any, int]] = []
        self.logged: list[dict[str, Any]] = []
        self.labels: list[Any] = []
        self.offset = 0.5

    def fit_final(self, table: pd.DataFrame, name: str, tuned: Any, *, year: int) -> Any:
        self.fits.append((table, name, tuned, year))
        return SimpleNamespace(
            model=Model(self.offset), fitted="fitted", setting=SETTING, inner=INNER
        )

    def load_labels(self, store: Any, tz: Any) -> pd.DataFrame:
        store.put("marker", b"private")
        self.labels.append(tz)
        return pd.DataFrame({"site_id": "s1", "target_day": DAYS, "label": LABELS})

    def log_final(self, **kwargs: Any) -> str:
        self.logged.append(kwargs)
        return "run-123"


def _model_dir(tmp_path: Path) -> Path:
    return tmp_path / "data" / "models"


def _model_file(model: Any, fitted: Any) -> bytes:
    assert isinstance(model, Model)
    assert fitted == "fitted"
    return b"model bytes"


@pytest.fixture
def run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Iterator[tuple[Run, Callable[[float], None], FakeAws]]:
    made = Run()
    monkeypatch.setattr(logutil, "configure", lambda: None)
    use_settings(monkeypatch, settings())
    monkeypatch.setattr(models, "FEATURES", ("pm_mean_d1",))
    monkeypatch.setattr(history, "OUT_DIR", tmp_path / "features")
    (tmp_path / "features").mkdir()
    days = [*DAYS, NO_LABEL_ROW]
    pd.DataFrame(
        {"site_id": "s1", "target_day": days, "pm_mean_d1": [9.0] * len(days), "other": 1.0}
    ).to_parquet(tmp_path / "features" / history.TABLE_NAME, index=False)
    monkeypatch.setattr(run_cv, "REPORT_DIR", tmp_path / "cv")
    (tmp_path / "cv").mkdir()
    monkeypatch.setattr(run_cv, "load_labels", made.load_labels)
    monkeypatch.setattr(run_models, "MODELS", {NAME: lambda table: ("tuned", len(table))})
    monkeypatch.setattr(sequence, "model_file", _model_file)
    monkeypatch.setattr(final_fit, "headline_model", lambda: NAME)
    monkeypatch.setattr(final_fit, "fit_final", made.fit_final)
    monkeypatch.setattr(final_fit, "log_final", made.log_final)
    monkeypatch.setattr(final_fit, "MODEL_DIR", _model_dir(tmp_path))
    tracking = ModuleType("airwatch.training.tracking")
    tracking.DB_PATH = DB  # type: ignore[attr-defined]
    tracking.artifact_location = lambda bucket: f"s3://{bucket}/models/mlflow/"  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "airwatch.training.tracking", tracking)
    monkeypatch.setattr(training, "tracking", tracking, raising=False)

    def cv_mae(mae: float) -> None:
        folds = [
            {"forecast": "xgboost", "fold": YEAR, "mae": 9.9},
            {"forecast": NAME, "fold": YEAR - 1, "mae": 9.9},
            {"forecast": NAME, "fold": YEAR, "mae": mae},
        ]
        (tmp_path / "cv" / f"{NAME}.json").write_text(json.dumps({"folds": folds}), "utf-8")

    with fake_aws(monkeypatch) as fake:
        yield made, cv_mae, fake


def _messages(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == final_fit.log.name]


@pytest.mark.parametrize(
    "case",
    [
        pytest.param((0.5, 0, "same"), id="equal"),
        pytest.param((0.5 + 1e-12, 0, "same"), id="within-1e-9"),
        pytest.param((0.5 + 1e-6, 1, "DIFFERENT"), id="past-1e-9"),
        pytest.param((0.5 + 5e-9, 1, "DIFFERENT"), id="past-1e-9-within-1e-8"),
        pytest.param((2.5, 1, "DIFFERENT"), id="no-relative-slack"),
    ],
)
def test_reproduce_exits_1_unless_the_mae_matches_cv(
    run: tuple[Run, Callable[[float], None], FakeAws],
    caplog: pytest.LogCaptureFixture,
    tmp_path: Path,
    case: tuple[float, int, str],
) -> None:
    cv, code, word = case
    made, cv_mae, _ = run
    cv_mae(cv)
    with caplog.at_level(logging.INFO, logger=final_fit.log.name):
        assert final_fit.main(["--reproduce", str(YEAR)]) == code
    [line] = _messages(caplog)
    assert line.startswith(f"{NAME} fitted for {YEAR} in ")
    assert line.endswith(f'setting {{"hidden": 16}}; MAE 0.500000, CV report {cv:.6f}: {word}')
    assert made.logged == []
    assert not _model_dir(tmp_path).parent.exists()


def test_reproduce_fits_for_the_given_year_on_the_labelled_table(
    run: tuple[Run, Callable[[float], None], FakeAws],
) -> None:
    made, cv_mae, _ = run
    cv_mae(0.5)
    final_fit.main(["--reproduce", str(YEAR)])
    [(table, name, tuned, year)] = made.fits
    assert (name, tuned, year) == (NAME, ("tuned", len(DAYS) + 1), YEAR)
    assert table["label"].equals(pd.Series([*LABELS, float("nan")]))
    assert table["target_day"].iloc[-1] == NO_LABEL_ROW
    assert table.columns.tolist() == ["site_id", "target_day", "pm_mean_d1", "label"]


def test_the_final_fit_saves_and_logs_the_headline_model(
    run: tuple[Run, Callable[[float], None], FakeAws],
    caplog: pytest.LogCaptureFixture,
    tmp_path: Path,
) -> None:
    made, _, _ = run
    with caplog.at_level(logging.INFO, logger=final_fit.log.name):
        assert final_fit.main([]) == 0
    path = _model_dir(tmp_path) / f"{NAME}_final.bin"
    assert path.read_bytes() == b"model bytes"
    assert [year for *_, year in made.fits] == [final_fit.FINAL_YEAR]
    assert made.logged == [
        {
            "name": NAME,
            "year": final_fit.FINAL_YEAR,
            "setting": SETTING,
            "inner": INNER,
            "model_path": path,
            "db": DB,
            "artifacts": f"s3://{PRIVATE_BUCKET}/models/mlflow/",
        }
    ]
    [line] = _messages(caplog)
    assert line.startswith(f"{NAME} fitted for {final_fit.FINAL_YEAR} in ")
    assert line.endswith(
        f'setting {{"hidden": 16}}; {path.as_posix()} '
        f"(sha256 {final_fit.sha256(b'model bytes')[:12]}); MLflow run run-123"
    )


def test_the_labels_come_from_the_private_bucket_in_the_city_zone(
    run: tuple[Run, Callable[[float], None], FakeAws],
) -> None:
    made, _, aws = run
    final_fit.main([])
    assert made.labels == [TOKYO]
    assert aws.objects(PRIVATE_BUCKET) == {"marker": b"private"}
    assert aws.objects(PUBLIC_BUCKET) == {}
    assert aws.sessions == [{"profile_name": PROFILE, "region_name": REGION}]


@pytest.mark.usefixtures("run")
def test_reproduce_refuses_a_year_the_cv_report_lacks(tmp_path: Path) -> None:
    folds = [
        {"forecast": "xgboost", "fold": YEAR, "mae": 0.5},
        {"forecast": NAME, "fold": 2023, "mae": 0.5},
    ]
    (tmp_path / "cv" / f"{NAME}.json").write_text(json.dumps({"folds": folds}), "utf-8")
    with pytest.raises(final_fit.FinalFitError, match=r"^fold_missing: tcn, 2024$"):
        final_fit.main(["--reproduce", str(YEAR)])


@pytest.mark.usefixtures("run")
def test_a_second_final_fit_reuses_the_model_folder(tmp_path: Path) -> None:
    assert final_fit.main([]) == 0
    assert final_fit.main([]) == 0
    assert (_model_dir(tmp_path) / f"{NAME}_final.bin").read_bytes() == b"model bytes"


@pytest.mark.usefixtures("run")
def test_the_fit_time_logged_is_the_time_it_took(
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#350: the time is the clock's reading after the fit less the one before it."""
    readings = iter([100.0, 112.0])
    monkeypatch.setattr(final_fit, "time", SimpleNamespace(perf_counter=lambda: next(readings)))
    with caplog.at_level(logging.INFO, logger=final_fit.log.name):
        assert final_fit.main([]) == 0
    [line] = _messages(caplog)
    assert line.startswith(f"{NAME} fitted for {final_fit.FINAL_YEAR} in 12 s: ")


@pytest.mark.parametrize(("cv", "code"), [(0.5, 0), (2.5, 1)])
def test_reproduce_with_save_writes_the_folds_model_file_and_logs_nothing(
    run: tuple[Run, Callable[[float], None], FakeAws],
    tmp_path: Path,
    cv: float,
    code: int,
) -> None:
    made, cv_mae, _ = run
    cv_mae(cv)
    assert final_fit.main(["--reproduce", str(YEAR), "--save"]) == code
    path = _model_dir(tmp_path) / f"{NAME}_fold{YEAR}.bin"
    assert path.read_bytes() == b"model bytes"
    assert sorted(p.name for p in _model_dir(tmp_path).iterdir()) == [path.name]
    assert made.logged == []


def test_save_without_reproduce_is_refused(
    run: tuple[Run, Callable[[float], None], FakeAws],
    tmp_path: Path,
) -> None:
    made, _, _ = run
    with pytest.raises(SystemExit) as stopped:
        final_fit.main(["--save"])
    assert stopped.value.code == 2
    assert made.fits == []
    assert not _model_dir(tmp_path).parent.exists()

"""The MLflow logbook on the owner's PC (#23, T17; D-066), offline.

A run logged through `training.tracking` lands in the local SQLite store with its parameters,
metrics and files, and can be found again by its ID. In use the files go to the private bucket;
here a local folder stands in for it. An experiment already pointing its files elsewhere is
refused, so runs never land somewhere unexpected.

MLflow comes through the `tracking` fixture, never a top-level import: every worker collects
this file. Building a store takes about 10 s with coverage, so the tests that need one carry
`mlflow` and run in their own CI job (D-068), copying one store built per run
(`mlflow_template`, tests/conftest.py). So does every other test here: importing MLflow takes
about 2 s alone and 10 s in a full run (#184), so the core suite never loads it. Locally:
`PYTHONWARNDEFAULTENCODING=1 uv run pytest -m mlflow -n 0`.
"""

import shutil
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from airwatch.errors import ReportableError


@pytest.fixture(scope="module")
def db(tmp_path_factory: pytest.TempPathFactory, mlflow_template: Path) -> Path:
    path = tmp_path_factory.mktemp("store") / "mlflow.db"
    shutil.copyfile(mlflow_template, path)
    return path


@pytest.fixture
def mlflow(tracking: ModuleType) -> Any:
    return tracking.mlflow


@pytest.mark.mlflow
def test_the_store_and_the_files_have_fixed_homes(tracking: ModuleType, tmp_path: Path) -> None:
    assert tracking.artifact_location("pm25-forecast-data-65bc08") == (
        "s3://pm25-forecast-data-65bc08/models/mlflow"
    )
    uri = tracking.tracking_uri(tmp_path / "mlflow.db")
    assert uri.startswith("sqlite:///")
    assert uri.endswith("/mlflow.db")


@pytest.mark.mlflow
def test_start_makes_the_store_folders_of_a_fresh_clone(
    tracking: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`data/mlflow/` doesn't exist in a fresh clone; MLflow itself is stopped before any store."""

    class StopError(Exception):
        pass

    def stop(_: str) -> None:
        raise StopError

    monkeypatch.setattr(tracking.mlflow, "set_tracking_uri", stop)
    db = tmp_path / "data" / "mlflow" / "mlflow.db"
    with pytest.raises(StopError):
        tracking.start(db, (tmp_path / "files").as_uri())
    assert db.parent.is_dir()
    assert not db.exists()


@pytest.mark.mlflow
def test_a_logged_run_is_stored_and_found_again(
    tracking: ModuleType, mlflow: Any, db: Path, tmp_path: Path
) -> None:
    files = (tmp_path / "files").as_uri()
    experiment_id = tracking.start(db, files)
    with mlflow.start_run() as run:
        mlflow.log_param("variant", "persistence")
        mlflow.log_metric("cv_mae", 3.452)
        mlflow.log_text("hello", "notes.txt")
    assert db.is_file()
    assert run.info.experiment_id == experiment_id
    found = mlflow.get_run(run.info.run_id)
    assert found.data.params == {"variant": "persistence"}
    assert found.data.metrics == {"cv_mae": 3.452}
    assert [p.read_text(encoding="utf-8") for p in (tmp_path / "files").rglob("notes.txt")] == [
        "hello"
    ]
    assert tracking.run_exists(db, "0" * 32) is False
    assert mlflow.get_experiment(experiment_id).name == tracking.EXPERIMENT
    mlflow.set_tracking_uri((tmp_path / "elsewhere").as_uri())
    assert tracking.run_exists(db, run.info.run_id) is True, "it reads the store it's given"


@pytest.mark.mlflow
def test_starting_twice_reuses_the_experiment(
    tracking: ModuleType, db: Path, tmp_path: Path
) -> None:
    files = (tmp_path / "files").as_uri()
    assert tracking.start(db, files, "twice") == tracking.start(db, files, "twice")


@pytest.mark.mlflow
def test_an_experiment_storing_its_files_elsewhere_is_refused(
    tracking: ModuleType, db: Path, tmp_path: Path
) -> None:
    tracking.start(db, (tmp_path / "a").as_uri(), "moved")
    with pytest.raises(
        tracking.TrackingError, match=r"^artifact_location_differs: experiment moved"
    ):
        tracking.start(db, (tmp_path / "b").as_uri(), "moved")
    assert issubclass(tracking.TrackingError, ReportableError)

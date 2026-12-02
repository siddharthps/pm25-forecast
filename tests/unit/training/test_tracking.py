"""The MLflow logbook on the owner's PC (#23, T17; D-066), offline.

A run logged through `training.tracking` lands in the local SQLite store with its parameters,
metrics and files, and can be found again by its ID. In use the files go to the private bucket;
here a local folder stands in for it. An experiment already pointing its files elsewhere is
refused, so runs never land somewhere unexpected.
"""

from pathlib import Path

import mlflow
import pytest

from airwatch.errors import ReportableError
from airwatch.training.tracking import (
    EXPERIMENT,
    TrackingError,
    artifact_location,
    run_exists,
    start,
    tracking_uri,
)


def test_the_store_and_the_files_have_fixed_homes(tmp_path: Path) -> None:
    assert artifact_location("pm25-forecast-data-65bc08") == (
        "s3://pm25-forecast-data-65bc08/models/mlflow"
    )
    uri = tracking_uri(tmp_path / "mlflow.db")
    assert uri.startswith("sqlite:///")
    assert uri.endswith("/mlflow.db")


@pytest.fixture(scope="module")
def db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One store for the module (MLflow migrates each new store, which takes seconds), two
    folders deeper than any that exists, as `data/mlflow/` is in a fresh clone."""
    return tmp_path_factory.mktemp("store") / "data" / "mlflow" / "mlflow.db"


def test_a_logged_run_is_stored_and_found_again(db: Path, tmp_path: Path) -> None:
    files = (tmp_path / "files").as_uri()
    experiment_id = start(db, files)
    with mlflow.start_run() as run:
        mlflow.log_param("variant", "persistence")
        mlflow.log_metric("cv_mae", 3.452)
        mlflow.log_text("hello", "notes.txt")
    assert db.is_file()
    assert run.info.experiment_id == experiment_id
    found = mlflow.get_run(run.info.run_id)
    assert found.data.params == {"variant": "persistence"}
    assert found.data.metrics == {"cv_mae": 3.452}
    assert [p.read_text() for p in (tmp_path / "files").rglob("notes.txt")] == ["hello"]
    assert run_exists(db, "0" * 32) is False
    assert mlflow.get_experiment(experiment_id).name == EXPERIMENT
    mlflow.set_tracking_uri((tmp_path / "elsewhere").as_uri())
    assert run_exists(db, run.info.run_id) is True, "it reads the store it's given, not MLflow's"


def test_starting_twice_reuses_the_experiment(db: Path, tmp_path: Path) -> None:
    files = (tmp_path / "files").as_uri()
    assert start(db, files, "twice") == start(db, files, "twice")


def test_an_experiment_storing_its_files_elsewhere_is_refused(db: Path, tmp_path: Path) -> None:
    start(db, (tmp_path / "a").as_uri(), "moved")
    with pytest.raises(TrackingError, match=r"^artifact_location_differs: experiment moved"):
        start(db, (tmp_path / "b").as_uri(), "moved")
    assert issubclass(TrackingError, ReportableError)

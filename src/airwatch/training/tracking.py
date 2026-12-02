"""The MLflow logbook on the owner's PC (#23, T17; D-066).

Runs live in a local SQLite store (`data/mlflow/mlflow.db`, gitignored), and their files in the
private bucket under `models/mlflow/`. Only training uses MLflow: the daily run reads the model
pointer instead (`forecast.pointer`). An experiment whose files already go somewhere else is
refused, so a run never lands in an unexpected place.
"""

from __future__ import annotations

from pathlib import Path

import mlflow
from mlflow.exceptions import MlflowException
from mlflow.tracking import MlflowClient

from airwatch.errors import ReportableError

__all__ = [
    "DB_PATH",
    "EXPERIMENT",
    "TrackingError",
    "artifact_location",
    "run_exists",
    "start",
    "tracking_uri",
]

DB_PATH = Path("data/mlflow/mlflow.db")
EXPERIMENT = "pm25-cv"


class TrackingError(ReportableError):
    """The logbook isn't set up the way D-066 says."""


def tracking_uri(db_path: Path) -> str:
    return f"sqlite:///{db_path.resolve().as_posix()}"


def artifact_location(bucket: str) -> str:
    return f"s3://{bucket}/models/mlflow"


def start(db_path: Path, artifacts: str, experiment: str = EXPERIMENT) -> str:
    """Point MLflow at the local store and the experiment, creating both if new. Returns its ID."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    mlflow.set_tracking_uri(tracking_uri(db_path))
    found = mlflow.get_experiment_by_name(experiment)
    if found is None:
        experiment_id = mlflow.create_experiment(experiment, artifact_location=artifacts)
    elif found.artifact_location != artifacts:
        raise TrackingError(f"artifact_location_differs: experiment {experiment}")
    else:
        experiment_id = found.experiment_id
    mlflow.set_experiment(experiment_id=experiment_id)
    return str(experiment_id)


def run_exists(db_path: Path, run_id: str) -> bool:
    try:
        MlflowClient(tracking_uri(db_path)).get_run(run_id)
    except MlflowException:
        return False
    return True

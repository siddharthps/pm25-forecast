"""The headline's final fit: CV's recipe run as the fold after the data (#207, D-082).

The model is D-010's choice, read from `results.json` (`headline.model`, D-081). Its training
rows are the outer fold's for 2025: every labelled development row through 30 December 2024
(the gap day dropped, as every CV fold). Nested tuning chooses the setting on 2022 to 2024
(`Tuned.choose`), needing no 2025 row (none exists here, D-008), then the setting is refitted on
all the training rows and written as a model file (`sequence.model_file`) under `data/models/`,
logged as one MLflow run with the file. Promotion is a separate step (`training.registry`).

`--reproduce 2024` is the known-number check: the same code fitted for a fold CV scored, whose
MAE on that fold's exam rows must equal the CV report's. With `--save` it also writes that fit's
model file, `<name>_fold2024.bin`, for T27's proof on 2024 (D-112); nothing goes to MLflow.

    AWS_PROFILE=pm25 uv run python -m airwatch.training.final_fit --reproduce 2024
    AWS_PROFILE=pm25 uv run python -m airwatch.training.final_fit
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

from airwatch.errors import ReportableError
from airwatch.features.history import DEV_LAST
from airwatch.training.cv import exam_mask
from airwatch.training.split import fold_masks, outer_fold

if TYPE_CHECKING:
    from collections.abc import Sequence

    from airwatch.training.sequence import Fitted, SequenceForecaster
    from airwatch.training.tuning import Setting, Tuned

__all__ = [
    "FINAL_YEAR",
    "MODEL_DIR",
    "Final",
    "FinalFitError",
    "fit_final",
    "headline_model",
    "log_final",
    "main",
    "sha256",
    "training_rows",
]

log = logging.getLogger(__name__)

FINAL_YEAR = DEV_LAST.year + 1
MODEL_DIR = Path("data/models")
RESULTS = Path("results/results.json")
WITH_FILE = frozenset({"lstm", "tcn"})


class FinalFitError(ReportableError):
    """A final fit that can't be made as D-082 says."""


@dataclass(frozen=True)
class Final:
    name: str
    year: int
    setting: Setting
    inner: pd.DataFrame
    model: SequenceForecaster
    fitted: Fitted


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def headline_model(results: Path = RESULTS) -> str:
    """D-010's choice, as `results.json` holds it (D-081)."""
    model = json.loads(results.read_text(encoding="utf-8"))["headline"]["model"]
    if model is None:
        raise FinalFitError("no_headline: results.json has none")
    return str(model)


def training_rows(table: pd.DataFrame, year: int) -> pd.DataFrame:
    """The rows `year`'s outer fold trains on: labelled, up to the gap day before it."""
    train, _ = fold_masks(table, outer_fold(year))
    return table[train & table["label"].notna()]


def fit_final(table: pd.DataFrame, name: str, tuned: Tuned, *, year: int = FINAL_YEAR) -> Final:
    """Choose `name`'s setting for `year` by `tuned`'s nested tuning, then fit it (D-082)."""
    if name not in WITH_FILE:
        raise FinalFitError(f"no_model_file: {name} has no file format yet")
    train = training_rows(table, year)
    setting = tuned.choose(train, year)
    model: SequenceForecaster = tuned.make(setting)  # type: ignore[assignment]
    return Final(name, year, setting, tuned.inner, model, model.fit(train))


def log_final(  # noqa: PLR0913  (what was fitted, its file, and where the logbook is)
    *,
    name: str,
    year: int,
    setting: Setting,
    inner: pd.DataFrame,
    model_path: Path,
    db: Path,
    artifacts: str,
) -> str:
    """One MLflow run: the model, the year it's fitted for, its setting, the file and its hash."""
    import mlflow  # noqa: PLC0415

    from airwatch.training import tracking  # noqa: PLC0415

    tracking.start(db, artifacts)
    with mlflow.start_run(run_name=f"{name} final") as run:
        mlflow.log_params(
            {
                "model": name,
                "fit_for_year": year,
                "setting": json.dumps(setting, sort_keys=True),
                "sha256": sha256(model_path.read_bytes()),
            }
        )
        mlflow.log_artifact(str(model_path))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "inner.csv"
            inner.to_csv(path, index=False)
            mlflow.log_artifact(str(path))
        return str(run.info.run_id)


def _fold_mae(report: dict[str, Any], name: str, year: int) -> float:
    for row in report["folds"]:
        if row["forecast"] == name and int(row["fold"]) == year:
            return float(row["mae"])
    raise FinalFitError(f"fold_missing: {name}, {year}")


def main(argv: Sequence[str] | None = None) -> int:
    import boto3  # noqa: PLC0415

    from airwatch.config import get_settings  # noqa: PLC0415
    from airwatch.features.history import OUT_DIR, TABLE_NAME  # noqa: PLC0415
    from airwatch.logutil import configure  # noqa: PLC0415
    from airwatch.storage import S3Store  # noqa: PLC0415
    from airwatch.training import tracking  # noqa: PLC0415
    from airwatch.training.models import FEATURES  # noqa: PLC0415
    from airwatch.training.run_cv import REPORT_DIR, load_labels  # noqa: PLC0415
    from airwatch.training.run_models import MODELS  # noqa: PLC0415
    from airwatch.training.sequence import model_file  # noqa: PLC0415

    parser = argparse.ArgumentParser(description="The headline's final fit (D-082).")
    parser.add_argument("--reproduce", type=int, help="fit for a CV year; compare its MAE")
    parser.add_argument("--save", action="store_true", help="with --reproduce: keep its model file")
    args = parser.parse_args(argv)
    if args.save and not args.reproduce:
        parser.error("--save needs --reproduce")
    configure()
    settings = get_settings()
    session = boto3.Session(profile_name=settings.aws_profile, region_name=settings.aws_region)
    store = S3Store(session.client("s3"), settings.data_bucket)
    name = headline_model()
    started = time.perf_counter()
    features = pd.read_parquet(OUT_DIR / TABLE_NAME, columns=["site_id", "target_day", *FEATURES])
    table = features.merge(
        load_labels(store, settings.city_tz), on=["site_id", "target_day"], how="left"
    )
    year = args.reproduce or FINAL_YEAR
    final = fit_final(table, name, MODELS[name](table), year=year)
    seconds = time.perf_counter() - started
    if args.reproduce:
        _, valid_mask = fold_masks(table, outer_fold(year))
        valid = table[valid_mask & exam_mask(table)]
        yhat = final.model.forecast(final.fitted, valid)
        mae = float(np.mean(np.abs(yhat - valid["label"].to_numpy(float))))
        report = json.loads((REPORT_DIR / f"{name}.json").read_text(encoding="utf-8"))
        expected = _fold_mae(report, name, year)
        same = bool(np.isclose(mae, expected, rtol=0, atol=1e-9))
        if args.save:
            MODEL_DIR.mkdir(parents=True, exist_ok=True)
            saved = MODEL_DIR / f"{name}_fold{year}.bin"
            saved.write_bytes(model_file(final.model, final.fitted))
            log.info("saved %s", saved.as_posix())
        log.info(
            "%s fitted for %d in %.0f s: setting %s; MAE %.6f, CV report %.6f: %s",
            name,
            year,
            seconds,
            json.dumps(final.setting),
            mae,
            expected,
            "same" if same else "DIFFERENT",
        )
        return 0 if same else 1
    data = model_file(final.model, final.fitted)
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    path = MODEL_DIR / f"{name}_final.bin"
    path.write_bytes(data)
    run_id = log_final(
        name=name,
        year=year,
        setting=final.setting,
        inner=final.inner,
        model_path=path,
        db=tracking.DB_PATH,
        artifacts=tracking.artifact_location(settings.data_bucket),
    )
    log.info(
        "%s fitted for %d in %.0f s: setting %s; %s (sha256 %s); MLflow run %s",
        name,
        year,
        seconds,
        json.dumps(final.setting),
        path.as_posix(),
        sha256(data)[:12],
        run_id,
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

"""One model in nested CV on the real history, logged to MLflow (D-066, D-072, D-074 to D-076).

Joins the feature table (T15, `data/features/`) to each target day's AQS label (2009-2024 parts
only, cut at the period's end), then scores one tuned model next to persistence on the
2019-2024 folds (D-065), and scores the same forecasts again on CAMS's rows (the exam rows with a
CAMS daily mean, 2022-2024) beside persistence and CAMS there (D-065's CAMS table, #196). Each
outer year's setting is chosen on the three years before it
(D-072). The report (each year's MAE and choice, every inner score; no 2025 number) and every
exam row's forecasts (`<model>_forecasts.parquet`, #201: re-scored on any rows by `cv.rescore`)
go to `data/reports/cv/`, and one MLflow run in the `pm25-cv` experiment holds the same (D-066). The
LSTM and the TCN read their windows from the table's inputs, never its labels (D-075, D-076);
their runs also record the CPU seconds of every process, for the GPU question on #26.
MLflow is imported inside the functions that log, as the tests do (2.4 s per import, #23).

    AWS_PROFILE=pm25 uv run python -m airwatch.training.run_models --model ridge
"""

from __future__ import annotations

import argparse
import json
import logging
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NamedTuple

import boto3
import pandas as pd

from airwatch.config import get_settings
from airwatch.errors import ReportableError
from airwatch.features.history import OUT_DIR, TABLE_NAME
from airwatch.logutil import configure
from airwatch.observations.sites import TRAINING_SITES
from airwatch.storage import S3Store
from airwatch.training.baselines import cams, persistence
from airwatch.training.cv import cross_validate_keeping_forecasts, fold_means
from airwatch.training.models import FEATURES, SEED
from airwatch.training.run_cv import REPORT_DIR, load_cams, load_labels, to_json
from airwatch.training.selection import mean_se
from airwatch.training.sequence import (
    BATCH,
    DROPOUT,
    KERNEL,
    MAX_EPOCHS,
    PATIENCE,
    RATE,
    THREADS,
    inputs_from,
)
from airwatch.training.split import require_dev
from airwatch.training.tuning import (
    BOOST_COLUMNS,
    BOOST_RATE,
    FOREST_TREES,
    LSTM_WORKERS,
    Tuned,
    tuned_forest,
    tuned_lgbm,
    tuned_lstm,
    tuned_ridge,
    tuned_tcn,
    tuned_xgb,
)

__all__ = ["FIXED", "MODELS", "Evaluation", "evaluate", "log_run", "parse_args", "save_report"]

log = logging.getLogger(__name__)

MODELS: Mapping[str, Callable[[pd.DataFrame], Tuned]] = {
    "ridge": lambda _table: tuned_ridge(),
    "forest": lambda _table: tuned_forest(),
    "xgboost": lambda _table: tuned_xgb(),
    "lightgbm": lambda _table: tuned_lgbm(),
    "lstm": lambda table: tuned_lstm(inputs_from(table)),
    "tcn": lambda table: tuned_tcn(inputs_from(table)),
}
BOOSTED: Mapping[str, Any] = {
    "learning_rate": BOOST_RATE,
    "columns_per_tree": BOOST_COLUMNS,
    "row_sampling": 1.0,
    "seed": SEED,
}
FIXED: Mapping[str, Mapping[str, Any]] = {
    "ridge": {},
    "forest": {"trees": FOREST_TREES, "seed": SEED},
    "xgboost": BOOSTED,
    "lightgbm": BOOSTED,
    "lstm": {
        "max_epochs": MAX_EPOCHS,
        "patience": PATIENCE,
        "learning_rate": RATE,
        "batch": BATCH,
        "layers": 1,
        "dropout": DROPOUT,
        "loss": "squared_error",
        "seed": SEED,
        "threads": THREADS,
        "workers": LSTM_WORKERS,
    },
    "tcn": {
        "max_epochs": MAX_EPOCHS,
        "patience": PATIENCE,
        "learning_rate": RATE,
        "batch": BATCH,
        "kernel": KERNEL,
        "filters_per_block": 1,
        "dropout": DROPOUT,
        "dropout_at": "head",
        "loss": "squared_error",
        "seed": SEED,
        "threads": THREADS,
        "workers": LSTM_WORKERS,
    },
}


class Evaluation(NamedTuple):
    """One model's CV run: the summary, the inner scores, every exam row's forecasts (#201)."""

    summary: dict[str, Any]
    inner: pd.DataFrame
    forecasts: pd.DataFrame


def evaluate(table: pd.DataFrame, name: str, tuned: Tuned) -> Evaluation:
    """Score `tuned` next to persistence on every fold, and on CAMS's rows beside CAMS. Returns
    the summary, the inner scores and every exam row's forecasts (#201)."""
    if "cams_mean" not in table.columns:
        raise ReportableError("the run table has no cams_mean column (D-065, #196)")
    results, on_cams, forecasts = cross_validate_keeping_forecasts(
        table,
        {"persistence": persistence, name: tuned},
        subset=("cams_mean",),
        extra={"cams": cams},
    )
    model = results[results["forecast"] == name].set_index("fold")
    base = results[results["forecast"] == "persistence"].set_index("fold")
    cv_mae, cv_mae_se = mean_se(model["mae"])
    persistence_mae = float(base["mae"].mean())
    grid = [dict(s) for s in tuned.grid]
    summary = {
        "model": name,
        "grid": grid,
        "chosen": {
            int(year): {"place": grid.index(dict(s)), "setting": dict(s)}
            for year, s in sorted(tuned.chosen.items())
        },
        "folds": results.to_dict("records"),
        "cv_mae": cv_mae,
        "cv_mae_se": cv_mae_se,
        "cv_persistence_mae": persistence_mae,
        "cv_skill": 1.0 - cv_mae / persistence_mae,
        "cams_rows": {
            "folds": on_cams.to_dict("records"),
            "means": {str(k): v for k, v in fold_means(on_cams).to_dict("index").items()},
        },
    }
    return Evaluation(summary, tuned.inner, forecasts)


def _markdown(summary: dict[str, Any]) -> str:
    folds = pd.DataFrame(summary["folds"])
    model = folds[folds["forecast"] == summary["model"]].set_index("fold")["mae"]
    base = folds[folds["forecast"] == "persistence"].set_index("fold")["mae"]
    on_cams = {k: v["mae"] for k, v in summary["cams_rows"]["means"].items()}
    lines = [
        f"# {summary['model']} in nested CV (2019-2024)",
        "",
        f"CV MAE {summary['cv_mae']:.3f} ± {summary['cv_mae_se']:.3f} (SE, {len(model)} folds); "
        f"persistence {summary['cv_persistence_mae']:.3f}.",
        "",
        f"On CAMS's rows (2022-2024, D-065): {summary['model']} {on_cams[summary['model']]:.3f}, "
        f"persistence {on_cams['persistence']:.3f}, CAMS {on_cams['cams']:.3f}.",
        "",
        "| Year | Setting | MAE | Persistence MAE |",
        "| ---: | ---: | ---: | ---: |",
    ]
    for year, mae in model.items():
        place = summary["chosen"][year]["place"]
        lines.append(f"| {year} | {place} | {mae:.3f} | {base[year]:.3f} |")
    lines += ["", "Settings (by place in the grid):", ""]
    lines += [f"{place}. `{json.dumps(s)}`" for place, s in enumerate(summary["grid"])]
    return "\n".join([*lines, ""])


def save_report(evaluation: Evaluation, report_dir: Path) -> list[Path]:
    """`<model>.json`, `<model>.md` and `<model>_inner.csv` (UTF-8, LF ends) and
    `<model>_forecasts.parquet` in `report_dir`; a forecast for a non-CV day writes nothing."""
    summary, inner, forecasts = evaluation
    require_dev(forecasts["target_day"])
    report_dir.mkdir(parents=True, exist_ok=True)
    name = summary["model"]
    paths = [
        report_dir / f"{name}.json",
        report_dir / f"{name}.md",
        report_dir / f"{name}_inner.csv",
    ]
    texts = [to_json(summary), _markdown(summary), inner.to_csv(index=False, lineterminator="\n")]
    for path, text in zip(paths, texts, strict=True):
        path.write_bytes(text.encode("utf-8"))
    kept = report_dir / f"{name}_forecasts.parquet"
    forecasts.to_parquet(kept, index=False)
    return [*paths, kept]


def log_run(
    evaluation: Evaluation,
    *,
    db: Path,
    artifacts: str,
    fixed: Mapping[str, Any] | None = None,
) -> str:
    """One MLflow run: the setup, each year's MAE and choice, the CV score, the report's files."""
    import mlflow  # noqa: PLC0415

    from airwatch.training import tracking  # noqa: PLC0415

    tracking.start(db, artifacts)
    summary = evaluation.summary
    name = summary["model"]
    with mlflow.start_run(run_name=name) as run:
        mlflow.log_params(
            {
                "model": name,
                "grid_size": len(summary["grid"]),
                "feature_table": TABLE_NAME,
                **(fixed or {}),
                **{f"chosen_{y}": json.dumps(c["setting"]) for y, c in summary["chosen"].items()},
            }
        )
        for row in summary["folds"]:
            prefix = "" if row["forecast"] == name else "persistence_"
            for metric in ("mae", "rmse", "skill", "usg_recall"):
                value = row[metric]
                if pd.notna(value):
                    mlflow.log_metric(f"{prefix}{metric}", float(value), step=int(row["fold"]))
        mlflow.log_metrics(
            {k: summary[k] for k in ("cv_mae", "cv_mae_se", "cv_persistence_mae", "cv_skill")}
        )
        on_cams = summary["cams_rows"]["means"]
        mlflow.log_metrics(
            {
                "cams_rows_mae": on_cams[name]["mae"],
                "cams_rows_persistence_mae": on_cams["persistence"]["mae"],
                "cams_rows_cams_mae": on_cams["cams"]["mae"],
            }
        )
        for key in ("seconds", "cpu_seconds"):
            if key in summary:
                mlflow.log_metric(key, summary[key])
        with tempfile.TemporaryDirectory() as tmp:
            for path in save_report(evaluation, Path(tmp)):
                mlflow.log_artifact(str(path))
    return str(run.info.run_id)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", required=True, choices=sorted(MODELS))
    return parser.parse_args(argv)


def main(  # pragma: no cover  (pure wiring: a read-only report)
    argv: Sequence[str] | None = None,
) -> int:
    from airwatch.training import tracking  # noqa: PLC0415

    args = parse_args(argv)
    configure()
    settings = get_settings()
    session = boto3.Session(profile_name=settings.aws_profile, region_name=settings.aws_region)
    store = S3Store(session.client("s3"), settings.data_bucket)
    started, cpu_started = time.perf_counter(), time.process_time()
    features = pd.read_parquet(OUT_DIR / TABLE_NAME, columns=["site_id", "target_day", *FEATURES])
    table = features.merge(
        load_labels(store, settings.city_tz), on=["site_id", "target_day"], how="left"
    )
    table = table.merge(
        load_cams(store, TRAINING_SITES, settings.city_tz), on=["site_id", "target_day"], how="left"
    )
    tuned = MODELS[args.model](table)
    evaluation = evaluate(table, args.model, tuned)
    summary = evaluation.summary
    summary["seconds"] = time.perf_counter() - started
    summary["cpu_seconds"] = time.process_time() - cpu_started + tuned.worker_cpu
    save_report(evaluation, REPORT_DIR)
    run_id = log_run(
        evaluation,
        db=tracking.DB_PATH,
        artifacts=tracking.artifact_location(settings.data_bucket),
        fixed=FIXED[args.model],
    )
    log.info(
        "%s: %d folds in %.0f s at %s; MLflow run %s; report %s",
        args.model,
        len(summary["chosen"]),
        summary["seconds"],
        datetime.now(UTC).isoformat(timespec="seconds"),
        run_id,
        REPORT_DIR / f"{args.model}.md",
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

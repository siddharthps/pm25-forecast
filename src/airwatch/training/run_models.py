"""One model in nested CV on the real history, logged to MLflow (D-066, D-072, D-074 to D-076).

Joins the feature table (T15, `data/features/`) to each target day's AQS label (2009-2024 parts
only, cut at the period's end), then scores one tuned model next to persistence on the
2019-2024 folds (D-065). Each outer year's setting is chosen on the three years before it
(D-072). The report (each year's MAE and choice, every inner score; no 2025 number) goes to
`data/reports/cv/`, and one MLflow run in the `pm25-cv` experiment holds the same (D-066). The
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
from typing import Any

import boto3
import pandas as pd

from airwatch.config import get_settings
from airwatch.features.history import OUT_DIR, TABLE_NAME
from airwatch.logutil import configure
from airwatch.storage import S3Store
from airwatch.training.baselines import persistence
from airwatch.training.cv import cross_validate
from airwatch.training.models import FEATURES, SEED
from airwatch.training.run_cv import REPORT_DIR, load_labels, to_json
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

__all__ = ["FIXED", "MODELS", "evaluate", "log_run", "parse_args", "save_report"]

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


def evaluate(table: pd.DataFrame, name: str, tuned: Tuned) -> tuple[dict[str, Any], pd.DataFrame]:
    """Score `tuned` next to persistence on every fold. Returns the summary and the inner scores."""
    results = cross_validate(table, {"persistence": persistence, name: tuned})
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
    }
    return summary, tuned.inner


def _markdown(summary: dict[str, Any]) -> str:
    folds = pd.DataFrame(summary["folds"])
    model = folds[folds["forecast"] == summary["model"]].set_index("fold")["mae"]
    base = folds[folds["forecast"] == "persistence"].set_index("fold")["mae"]
    lines = [
        f"# {summary['model']} in nested CV (2019-2024)",
        "",
        f"CV MAE {summary['cv_mae']:.3f} ± {summary['cv_mae_se']:.3f} (SE, {len(model)} folds); "
        f"persistence {summary['cv_persistence_mae']:.3f}.",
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


def save_report(summary: dict[str, Any], inner: pd.DataFrame, report_dir: Path) -> list[Path]:
    """`<model>.json`, `<model>.md` and `<model>_inner.csv` in `report_dir`, UTF-8 with LF ends."""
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
    return paths


def log_run(
    summary: dict[str, Any],
    inner: pd.DataFrame,
    *,
    db: Path,
    artifacts: str,
    fixed: Mapping[str, Any] | None = None,
) -> str:
    """One MLflow run: the setup, each year's MAE and choice, the CV score, the report's files."""
    import mlflow  # noqa: PLC0415

    from airwatch.training import tracking  # noqa: PLC0415

    tracking.start(db, artifacts)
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
        for key in ("seconds", "cpu_seconds"):
            if key in summary:
                mlflow.log_metric(key, summary[key])
        with tempfile.TemporaryDirectory() as tmp:
            for path in save_report(summary, inner, Path(tmp)):
                mlflow.log_artifact(str(path))
    return str(run.info.run_id)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", required=True, choices=sorted(MODELS))
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:  # pragma: no cover  (real edges only)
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
    tuned = MODELS[args.model](table)
    summary, inner = evaluate(table, args.model, tuned)
    summary["seconds"] = time.perf_counter() - started
    summary["cpu_seconds"] = time.process_time() - cpu_started + tuned.worker_cpu
    save_report(summary, inner, REPORT_DIR)
    run_id = log_run(
        summary,
        inner,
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

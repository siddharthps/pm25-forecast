"""T22's weather skew (#28; D-007, D-077): what forecast weather costs, in six monthly folds.

Six expanding folds inside 2024 validate July to December; each trains on target days up to two
days before its month (one gap day, D-008's rule at month scale). Per fold, on the same exam rows
(D-065: a label and a D-1 mean):

- **A on ERA5:** the main approach, XGBoost at its 2024 fold's setting, trained on the ERA5 table
  from 2009, forecasting with observed weather;
- **A on GFS:** that same fitted model, forecasting with the archived GFS forecasts;
- **B on GFS:** the forecasts-only variant, trained on the GFS table from 2024-01-20;
- **persistence,** the skill score's reference.

`results.json`'s `skew.weather_forecast_vs_observed_mae_gap` is A on GFS minus A on ERA5, the
mean of the six per-fold differences; B minus A on GFS is reported beside it. The two tables must
be equal outside the weather, so only the weather can explain a difference. B is a measuring
stick, never a headline candidate (D-010).

    AWS_PROFILE=pm25 uv run python -m airwatch.training.skew   # needs both feature tables
"""

from __future__ import annotations

import calendar
import json
import logging
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from airwatch.errors import ReportableError
from airwatch.features.build import CALENDAR_FEATURES, PM_FEATURES
from airwatch.training.baselines import persistence
from airwatch.training.cv import RESULT_COLUMNS, MissingForecastError, exam_mask, score
from airwatch.training.models import FEATURES
from airwatch.training.selection import mean_se, paired
from airwatch.training.split import DEV_FIRST, require_dev
from airwatch.training.tuning import XGB_GRID
from airwatch.weather.bulk import ARCHIVE_START

__all__ = [
    "A_FIRST",
    "B_FIRST",
    "FORECASTS",
    "SETTING",
    "MonthFold",
    "NoExamRowsError",
    "Predict",
    "TablesDifferError",
    "measure",
    "month_folds",
    "summarise",
    "xgb_fit",
]

log = logging.getLogger(__name__)

SETTING = XGB_GRID[16]
YEAR = 2024
VALID_MONTHS = range(7, 13)
A_FIRST = DEV_FIRST
B_FIRST = ARCHIVE_START
FORECASTS = ("persistence", "a_era5", "a_gfs", "b_gfs")
KEYS = ["site_id", "target_day"]
SAME_COLUMNS = ("label", *PM_FEATURES, *CALENDAR_FEATURES, "monitor")
REPORT_DIR = Path("data/reports/skew")

Predict = Callable[[pd.DataFrame], pd.Series]
Fit = Callable[[pd.DataFrame], Predict]


class TablesDifferError(ReportableError):
    """The ERA5 and GFS tables differ outside the weather, so the comparison would be unfair."""


class NoExamRowsError(ReportableError):
    """A declared fold has no exam rows, so its month would silently drop out of the mean."""


@dataclass(frozen=True)
class MonthFold:
    """One validation month of 2024 and the training days before its gap day."""

    month: int
    train_last: date
    valid_first: date
    valid_last: date

    @property
    def label(self) -> str:
        return f"{YEAR}-{self.month:02d}"


def month_folds() -> list[MonthFold]:
    """July to December 2024: each trains up to two days before its month, the day between a gap."""
    out = []
    for month in VALID_MONTHS:
        first = date(YEAR, month, 1)
        last = date(YEAR, month, calendar.monthrange(YEAR, month)[1])
        out.append(MonthFold(month, first - timedelta(days=2), first, last))
    return out


def xgb_fit(train: pd.DataFrame) -> Predict:
    """XGBoost at `SETTING`, fitted on `train`; forecasts any frame with the feature columns."""
    from airwatch.training.tuning import xgb_at  # noqa: PLC0415

    model = xgb_at(SETTING).fit(train[list(FEATURES)], train["label"].astype(float))

    def predict(valid: pd.DataFrame) -> pd.Series:
        return pd.Series(model.predict(valid[list(FEATURES)]), index=valid.index, dtype=float)

    return predict


def _same_outside_weather(era5: pd.DataFrame, gfs: pd.DataFrame) -> None:
    both = gfs[[*KEYS, *SAME_COLUMNS]].merge(
        era5[[*KEYS, *SAME_COLUMNS]],
        on=KEYS,
        how="left",
        suffixes=("_gfs", "_era5"),
        indicator=True,
    )
    missing = int((both["_merge"] != "both").sum())
    if missing:
        raise TablesDifferError(f"{missing} GFS row(s) missing from the ERA5 table")
    for column in SAME_COLUMNS:
        a, b = both[f"{column}_gfs"], both[f"{column}_era5"]
        differ = int((~((a == b) | (a.isna() & b.isna()))).sum())
        if differ:
            raise TablesDifferError(f"{column} differs on {differ} row(s)")


def _forecast(name: str, predict: Predict, valid: pd.DataFrame, fold: MonthFold) -> np.ndarray:
    out = pd.Series(predict(valid)).reindex(valid.index)
    blank = int(out.isna().sum())
    if blank:
        raise MissingForecastError(f"forecast_missing: {name}, fold {fold.label}, {blank} row(s)")
    return out.to_numpy(float)


def measure(
    era5: pd.DataFrame,
    gfs: pd.DataFrame,
    *,
    fit: Fit = xgb_fit,
    folds: Sequence[MonthFold] | None = None,
) -> pd.DataFrame:
    """One result row per (fold, forecast), every forecast on the same exam rows."""
    require_dev(era5["target_day"])
    require_dev(gfs["target_day"])
    _same_outside_weather(era5, gfs)
    exam = gfs[exam_mask(gfs)]
    rows = []
    for fold in folds or month_folds():
        days = exam["target_day"]
        valid_gfs = exam[days.between(fold.valid_first, fold.valid_last)].sort_values(KEYS)
        if valid_gfs.empty:
            raise NoExamRowsError(f"fold {fold.label} has no exam rows")
        valid_gfs = valid_gfs.reset_index(drop=True)
        valid_era5 = valid_gfs[KEYS].merge(era5, on=KEYS, how="left")
        train_a = era5[era5["target_day"].between(A_FIRST, fold.train_last)]
        train_b = gfs[gfs["target_day"].between(B_FIRST, fold.train_last)]
        predict_a = fit(train_a[train_a["label"].notna()])
        predict_b = fit(train_b[train_b["label"].notna()])
        y = valid_gfs["label"].to_numpy(float)
        base = persistence(train_a, valid_gfs).to_numpy(float)
        forecasts = {
            "persistence": base,
            "a_era5": _forecast("a_era5", predict_a, valid_era5, fold),
            "a_gfs": _forecast("a_gfs", predict_a, valid_gfs, fold),
            "b_gfs": _forecast("b_gfs", predict_b, valid_gfs, fold),
        }
        for name in FORECASTS:
            rows.append({"fold": fold.label, "forecast": name, **score(y, forecasts[name], base)})
    return pd.DataFrame(rows, columns=list(RESULT_COLUMNS))


def _mean_se(values: pd.Series) -> dict[str, float]:
    mean, se = mean_se(values)
    return {"mean": mean, "se": se}


def summarise(results: pd.DataFrame) -> dict[str, Any]:
    """Each forecast's mean MAE over the folds, and the two paired gaps (D-077)."""
    mae = {
        name: results[results["forecast"] == name].set_index("fold")["mae"] for name in FORECASTS
    }
    weather = paired(mae["a_gfs"], mae["a_era5"])
    trained = paired(mae["b_gfs"], mae["a_gfs"])
    return {
        "setting": dict(SETTING),
        "folds": results.to_dict("records"),
        "mae": {name: _mean_se(mae[name]) for name in FORECASTS},
        "weather_forecast_vs_observed_mae_gap": {"mean": weather[0], "se": weather[1]},
        "forecast_trained_vs_main_mae_gap": {"mean": trained[0], "se": trained[1]},
    }


def _markdown(summary: dict[str, Any]) -> str:
    folds = pd.DataFrame(summary["folds"]).pivot(index="fold", columns="forecast", values="mae")
    w, t = (
        summary["weather_forecast_vs_observed_mae_gap"],
        summary["forecast_trained_vs_main_mae_gap"],
    )
    lines = [
        "# Weather skew in six monthly folds (D-077)",
        "",
        f"A on GFS minus A on ERA5: {w['mean']:.3f} ± {w['se']:.3f} (SE). "
        f"B minus A on GFS: {t['mean']:.3f} ± {t['se']:.3f}.",
        "",
        "| Fold | " + " | ".join(FORECASTS) + " |",
        "| --- |" + " ---: |" * len(FORECASTS),
        *(
            f"| {fold} | " + " | ".join(f"{row[n]:.3f}" for n in FORECASTS) + " |"
            for fold, row in folds.iterrows()
        ),
        "",
    ]
    return "\n".join(lines)


def save_report(summary: dict[str, Any], report_dir: Path) -> list[Path]:
    """`weather.json` and `weather.md` in `report_dir`, UTF-8 with LF ends."""
    report_dir.mkdir(parents=True, exist_ok=True)
    paths = [report_dir / "weather.json", report_dir / "weather.md"]
    texts = [json.dumps(summary, indent=1, default=str) + "\n", _markdown(summary)]
    for path, text in zip(paths, texts, strict=True):
        path.write_bytes(text.encode("utf-8"))
    return paths


def reproduce_cv_2024(era5: pd.DataFrame, expected_mae: float) -> float:
    """The harness at the main CV's 2024 fold (all 2024, trained to 2023-12-30) must give
    T19's XGBoost 2024 MAE exactly, before its own results are trusted."""
    fold = MonthFold(0, date(2023, 12, 30), date(2024, 1, 1), date(2024, 12, 31))
    exam = era5[exam_mask(era5) & era5["target_day"].between(fold.valid_first, fold.valid_last)]
    train = era5[era5["target_day"].between(A_FIRST, fold.train_last) & era5["label"].notna()]
    got = float(
        np.mean(np.abs(xgb_fit(train)(exam).to_numpy(float) - exam["label"].to_numpy(float)))
    )
    if not np.isclose(got, expected_mae, rtol=0, atol=1e-9):
        raise ReportableError("the harness does not reproduce T19's 2024 XGBoost MAE")
    return got


def main() -> int:  # pragma: no cover  (pure wiring: a read-only report)
    import boto3  # noqa: PLC0415
    import mlflow  # noqa: PLC0415

    from airwatch.config import get_settings  # noqa: PLC0415
    from airwatch.features.history import GFS_TABLE_NAME, OUT_DIR, TABLE_NAME  # noqa: PLC0415
    from airwatch.logutil import configure  # noqa: PLC0415
    from airwatch.storage import S3Store  # noqa: PLC0415
    from airwatch.training import tracking  # noqa: PLC0415
    from airwatch.training.run_cv import load_labels  # noqa: PLC0415

    configure()
    settings = get_settings()
    session = boto3.Session(profile_name=settings.aws_profile, region_name=settings.aws_region)
    store = S3Store(session.client("s3"), settings.data_bucket)
    started = time.perf_counter()
    labels = load_labels(store, settings.city_tz)
    columns = [*KEYS, *FEATURES]
    era5 = pd.read_parquet(OUT_DIR / TABLE_NAME, columns=columns).merge(labels, on=KEYS, how="left")
    gfs = pd.read_parquet(OUT_DIR / GFS_TABLE_NAME, columns=columns).merge(
        labels, on=KEYS, how="left"
    )
    cv = json.loads(Path("data/reports/cv/xgboost.json").read_text(encoding="utf-8"))
    expected = next(
        r["mae"] for r in cv["folds"] if r["fold"] == YEAR and r["forecast"] == "xgboost"
    )
    reproduce_cv_2024(era5, float(expected))
    log.info("harness reproduces T19's 2024 XGBoost MAE")
    summary = summarise(measure(era5, gfs))
    summary["seconds"] = time.perf_counter() - started
    summary["computed_at_utc"] = datetime.now(UTC).isoformat(timespec="seconds")
    paths = save_report(summary, REPORT_DIR)
    tracking.start(tracking.DB_PATH, tracking.artifact_location(settings.data_bucket))
    with mlflow.start_run(run_name="skew_weather") as run:
        mlflow.log_params({"model": "xgboost", "setting": json.dumps(dict(SETTING))})
        mlflow.log_params({"feature_tables": f"{TABLE_NAME},{GFS_TABLE_NAME}"})
        for key in ("weather_forecast_vs_observed_mae_gap", "forecast_trained_vs_main_mae_gap"):
            mlflow.log_metric(key, summary[key]["mean"])
            mlflow.log_metric(f"{key}_se", summary[key]["se"])
        for name in FORECASTS:
            mlflow.log_metric(f"{name}_mae", summary["mae"][name]["mean"])
        with tempfile.TemporaryDirectory() as tmp:
            for path in save_report(summary, Path(tmp)):
                mlflow.log_artifact(str(path))
    log.info(
        "skew: %d folds in %.0f s; MLflow run %s; report %s",
        6,
        summary["seconds"],
        run.info.run_id,
        paths[1],
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

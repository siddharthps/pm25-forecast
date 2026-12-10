"""The CV harness (#22, T16; D-008, D-009, D-010, D-065).

For each fold (`training.split`), every forecaster gets the fold's training rows with a label
and returns forecasts for its exam rows: a valid label and a persistence forecast (D-1's mean),
plus any `require`d column (the CAMS table's `cams_mean`). Every forecast is scored on exactly
those rows, and one left blank on any of them is refused, so no forecast is scored on easier
rows. MAE is the headline (D-009); RMSE, the skill against persistence and the recall of days
rated Unhealthy for Sensitive Groups or worse are reported, never used to choose. A model's CV
score is its mean over the folds it has, each fold weighing the same (D-010).

`cross_validate_also_on` scores the same forecasts a second time on the exam rows that also
have the subset's columns (D-065's CAMS table: the rows with a CAMS mean), beside `extra`
forecasters there, such as CAMS itself (#196). Each forecaster is fitted once per fold: a
forecast for a row depends only on the training rows and that row, so scoring the subset of
its forecasts equals forecasting the subset alone.

`cross_validate_keeping_forecasts` also hands back every exam row's forecasts (#201): one row per
fold and exam row, a column per forecast (the extras blank off the subset), so `rescore` can score
them again on any rows in seconds, without a fit.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd

from airwatch.aqi import pm25_aqi
from airwatch.errors import ReportableError
from airwatch.training.baselines import persistence
from airwatch.training.split import fold_masks, folds, require_dev

__all__ = [
    "RESULT_COLUMNS",
    "USG_AQI",
    "Forecaster",
    "MissingForecastError",
    "cross_validate",
    "cross_validate_also_on",
    "cross_validate_keeping_forecasts",
    "exam_mask",
    "fold_means",
    "rescore",
    "score",
]

Forecaster = Callable[[pd.DataFrame, pd.DataFrame], pd.Series]
USG_AQI = 101
RESULT_COLUMNS = ("fold", "forecast", "n", "mae", "rmse", "skill", "usg_days", "usg_recall")
MEAN_COLUMNS = ("mae", "rmse", "skill", "usg_recall")
KEPT_IDS = ("fold", "site_id", "target_day", "label")
IN_SUBSET = "in_subset"


class MissingForecastError(ReportableError):
    """A forecast left an exam row blank, so it would be scored on different rows."""


def exam_mask(table: pd.DataFrame, require: Sequence[str] = ()) -> pd.Series:
    """Rows that count: a label, a persistence forecast, and every `require`d column."""
    mask = table["label"].notna() & table["pm_mean_d1"].notna()
    for column in require:
        mask &= table[column].notna()
    return mask


def _usg(values: np.ndarray) -> np.ndarray:
    return np.array([pm25_aqi(float(v)) >= USG_AQI for v in values], dtype=bool)


def score(y: np.ndarray, yhat: np.ndarray, base: np.ndarray) -> dict[str, Any]:
    """MAE, RMSE, skill against `base` (persistence) and USG-or-worse recall, on the same rows."""
    err = yhat - y
    mae = float(np.mean(np.abs(err)))
    base_mae = float(np.mean(np.abs(base - y)))
    usg = _usg(y)
    hits = usg & _usg(yhat)
    return {
        "n": len(y),
        "mae": mae,
        "rmse": float(np.sqrt(np.mean(err**2))),
        "skill": 1.0 - mae / base_mae if base_mae > 0 else float("nan"),
        "usg_days": int(usg.sum()),
        "usg_recall": float(hits.sum() / usg.sum()) if usg.any() else float("nan"),
    }


def _forecast(
    name: str, fn: Forecaster, train: pd.DataFrame, valid: pd.DataFrame, year: int
) -> np.ndarray:
    out = pd.Series(fn(train, valid)).reindex(valid.index)
    blank = int(out.isna().sum())
    if blank:
        raise MissingForecastError(f"forecast_missing: {name}, fold {year}, {blank} row(s) blank")
    return out.to_numpy(float)


def _check_names(forecasters: Mapping[str, Forecaster], extra: Mapping[str, Forecaster]) -> None:
    if "persistence" not in forecasters:
        raise ValueError("the forecasts must include persistence, the skill score's reference")
    for name in [*forecasters, *extra]:
        if name in (*KEPT_IDS, IN_SUBSET):
            raise ValueError(f"a forecast can't be named {name}")
    for name in extra:
        if name in forecasters:
            raise ValueError(f"{name} is both a forecast and an extra")


def _kept_frame(
    year: int, valid: pd.DataFrame, made: Mapping[str, np.ndarray], inside: np.ndarray
) -> pd.DataFrame:
    frame = valid[list(KEPT_IDS[1:])].reset_index(drop=True)
    frame.insert(0, "fold", year)
    for name, values in made.items():
        frame[name] = values
    frame[IN_SUBSET] = inside
    return frame


def _validate(  # noqa: PLR0913  (cross_validate's settings, and whether to keep the forecasts)
    table: pd.DataFrame,
    forecasters: Mapping[str, Forecaster],
    require: Sequence[str],
    subset: Sequence[str],
    extra: Mapping[str, Forecaster],
    *,
    keep: bool = False,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    _check_names(forecasters, extra)
    require_dev(table["target_day"])
    exam = exam_mask(table, require)
    rows, subset_rows, kept = [], [], []
    for fold in folds():
        train_mask, valid_mask = fold_masks(table, fold)
        train = table[train_mask & table["label"].notna()]
        valid = table[valid_mask & exam]
        if valid.empty:
            continue
        y = valid["label"].to_numpy(float)
        base = persistence(train, valid).to_numpy(float)
        inside = exam_mask(valid, subset).to_numpy(bool) if subset else np.zeros(len(valid), bool)
        made = {}
        for name, fn in forecasters.items():
            yhat = made[name] = _forecast(name, fn, train, valid, fold.year)
            rows.append({"fold": fold.year, "forecast": name, **score(y, yhat, base)})
            if inside.any():
                scored = score(y[inside], yhat[inside], base[inside])
                subset_rows.append({"fold": fold.year, "forecast": name, **scored})
        for name, fn in extra.items():
            made[name] = np.full(len(valid), np.nan)
            if inside.any():
                yhat = made[name][inside] = _forecast(name, fn, train, valid[inside], fold.year)
                scored = score(y[inside], yhat, base[inside])
                subset_rows.append({"fold": fold.year, "forecast": name, **scored})
        if keep:
            kept.append(_kept_frame(fold.year, valid, made, inside))
    columns = list(RESULT_COLUMNS)
    kept_columns = [*KEPT_IDS, *forecasters, *extra, IN_SUBSET]
    forecasts = pd.concat(kept, ignore_index=True) if kept else pd.DataFrame(columns=kept_columns)
    return (
        pd.DataFrame(rows, columns=columns),
        pd.DataFrame(subset_rows, columns=columns),
        forecasts[kept_columns],
    )


def cross_validate(
    table: pd.DataFrame, forecasters: Mapping[str, Forecaster], *, require: Sequence[str] = ()
) -> pd.DataFrame:
    """One result row per (fold, forecast), for every fold with exam rows."""
    return _validate(table, forecasters, require, (), {})[0]


def cross_validate_keeping_forecasts(
    table: pd.DataFrame,
    forecasters: Mapping[str, Forecaster],
    *,
    subset: Sequence[str] = (),
    extra: Mapping[str, Forecaster] | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """`cross_validate_also_on`'s two tables, and the forecasts they score (#201)."""
    return _validate(table, forecasters, (), subset, extra or {}, keep=True)


def cross_validate_also_on(
    table: pd.DataFrame,
    forecasters: Mapping[str, Forecaster],
    *,
    subset: Sequence[str],
    extra: Mapping[str, Forecaster],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """`cross_validate`'s results, and the same forecasts scored again on the exam rows that also
    have every `subset` column, with `extra` forecasters scored there too (D-065, #196)."""
    if not subset:
        raise ValueError("name the subset's columns")
    main, on_subset, _ = _validate(table, forecasters, (), subset, extra)
    return main, on_subset


def rescore(
    forecasts: pd.DataFrame, names: Sequence[str], *, extra: Sequence[str] = ()
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Kept forecasts scored again, as `cross_validate_also_on` scored them: `names` on every
    row and on the subset, `extra` on the subset only; persistence is the skill's reference."""
    rows, subset_rows = [], []
    for year in sorted(int(f) for f in forecasts["fold"].unique()):
        part = forecasts[forecasts["fold"] == year]
        y = part["label"].to_numpy(float)
        base = part["persistence"].to_numpy(float)
        inside = part[IN_SUBSET].to_numpy(bool)
        for name in names:
            yhat = part[name].to_numpy(float)
            rows.append({"fold": year, "forecast": name, **score(y, yhat, base)})
            if inside.any():
                scored = score(y[inside], yhat[inside], base[inside])
                subset_rows.append({"fold": year, "forecast": name, **scored})
        if inside.any():
            for name in extra:
                yhat = part[name].to_numpy(float)[inside]
                scored = score(y[inside], yhat, base[inside])
                subset_rows.append({"fold": year, "forecast": name, **scored})
    columns = list(RESULT_COLUMNS)
    return pd.DataFrame(rows, columns=columns), pd.DataFrame(subset_rows, columns=columns)


def fold_means(results: pd.DataFrame) -> pd.DataFrame:
    """Each forecast's mean over its folds, each fold weighing the same (D-010)."""
    grouped = results.groupby("forecast", sort=False)
    means = grouped[list(MEAN_COLUMNS)].mean()
    means["folds"] = grouped["fold"].count()
    means["n"] = grouped["n"].sum()
    return means

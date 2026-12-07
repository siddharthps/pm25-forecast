"""Nested tuning in time for Ridge, Random Forest, XGBoost, LightGBM, the LSTM and the TCN
(D-072, D-074, D-075, D-076; #24 to #27).

`Tuned` is a CV forecaster. It gets the outer fold's training rows (every year before the outer
year Y, the gap day dropped) and Y's rows to forecast, whose labels it never reads. Inside the
training rows it scores each setting on Y-3, Y-2 and Y-1, each trained on every year before it
with the gap day, on the same exam rows as the outer CV (a label and a persistence forecast).
The setting with the lowest mean MAE is refitted on all the training rows and forecasts Y; on
an exact tie the first in the grid wins, and the grids list the most regularised first.
XGBoost and LightGBM share a learning rate and a column share, and search matched tree sizes
(D-074). The LSTM searches window length by memory size, its 54 fits per outer year spread
over six single-thread worker processes; each fit's result doesn't depend on where it runs, so
the scores, the choice and the forecasts are those of one process (D-075). The TCN searches
the same windows by its channels, run the same way (D-076).
"""

from __future__ import annotations

import multiprocessing
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from datetime import date, timedelta
from functools import partial
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from airwatch.errors import ReportableError
from airwatch.training.cv import Forecaster, exam_mask
from airwatch.training.models import (
    BOOST_COLUMNS,
    BOOST_RATE,
    forecaster,
    forest,
    lgbm,
    ridge,
    xgb,
)
from airwatch.training.sequence import LSTMForecaster, TCNForecaster
from airwatch.training.split import DEV_FIRST, GAP_DAYS, Fold, fold_masks

if TYPE_CHECKING:
    from sklearn.pipeline import Pipeline

__all__ = [
    "BOOST_COLUMNS",
    "BOOST_RATE",
    "FOREST_GRID",
    "FOREST_TREES",
    "INNER_COLUMNS",
    "INNER_YEARS",
    "LGBM_GRID",
    "LSTM_GRID",
    "LSTM_WORKERS",
    "RIDGE_GRID",
    "TCN_GRID",
    "XGB_GRID",
    "NoInnerRowsError",
    "Setting",
    "Tuned",
    "forecast_job",
    "forest_at",
    "inner_folds",
    "lgbm_at",
    "lstm_at",
    "ridge_at",
    "tcn_at",
    "tuned_forest",
    "tuned_lgbm",
    "tuned_lstm",
    "tuned_ridge",
    "tuned_tcn",
    "tuned_xgb",
    "xgb_at",
]

Setting = Mapping[str, float]
INNER_YEARS = 3
INNER_COLUMNS = ("year", "inner_year", "setting", "n", "mae")

RIDGE_GRID: tuple[Setting, ...] = tuple({"alpha": 10 ** (e / 2)} for e in range(6, -7, -1))
FOREST_TREES = 300
FOREST_GRID: tuple[Setting, ...] = tuple(
    {"min_samples_leaf": leaf, "max_features": share}
    for leaf in (20, 10, 5, 3, 1)
    for share in (0.33, 0.5, 0.75, 1.0)
)
BOOST_LEAF_ROWS = (50, 20, 5)
BOOST_TREES = (150, 500, 1500)
XGB_GRID: tuple[Setting, ...] = tuple(
    {"max_depth": depth, "min_child_weight": rows, "n_estimators": trees}
    for depth in (3, 5, 7)
    for rows in BOOST_LEAF_ROWS
    for trees in BOOST_TREES
)
LGBM_GRID: tuple[Setting, ...] = tuple(
    {"num_leaves": leaves, "min_data_in_leaf": rows, "n_estimators": trees}
    for leaves in (8, 32, 128)
    for rows in BOOST_LEAF_ROWS
    for trees in BOOST_TREES
)
LSTM_GRID: tuple[Setting, ...] = tuple(
    {"window": window, "hidden": hidden} for window in (7, 14, 28) for hidden in (16, 32, 64)
)
LSTM_WORKERS = 6
TCN_GRID: tuple[Setting, ...] = tuple(
    {"window": window, "channels": channels} for window in (7, 14, 28) for channels in (8, 16, 32)
)


class NoInnerRowsError(ReportableError):
    """No inner year had an exam row, so no setting could be chosen."""


def inner_folds(year: int) -> list[Fold]:
    """The tuning folds for outer year `year`: the three years before it, as D-065's folds."""
    out = []
    for inner in range(year - INNER_YEARS, year):
        valid_first = date(inner, 1, 1)
        out.append(
            Fold(
                year=inner,
                train_first=DEV_FIRST,
                train_last=valid_first - timedelta(days=GAP_DAYS + 1),
                valid_first=valid_first,
                valid_last=date(inner, 12, 31),
            )
        )
    return out


def _outer_year(valid: pd.DataFrame) -> int:
    years = pd.to_datetime(valid["target_day"]).dt.year.unique()
    if len(years) != 1:
        raise ValueError(f"the rows to forecast span {len(years)} years, not one")
    return int(years[0])


def forecast_job(
    fn: Forecaster, fit: pd.DataFrame, scored: pd.DataFrame
) -> tuple[np.ndarray, float]:
    """One inner fit: the forecasts for `scored`, in its order, and the CPU seconds spent."""
    started = time.process_time()
    yhat = pd.Series(fn(fit, scored)).reindex(scored.index).to_numpy(float)
    return yhat, time.process_time() - started


class Tuned:
    """A CV forecaster choosing its setting by nested tuning; keeps every choice and score.

    With `workers` above 1 the inner fits run in that many fresh processes; `make` must then
    return forecasters that pickle, and `worker_cpu` sums the CPU seconds spent in them."""

    def __init__(
        self,
        grid: Sequence[Setting],
        make: Callable[[Setting], Forecaster],
        *,
        workers: int = 1,
    ) -> None:
        self.grid = tuple(grid)
        self.make = make
        self.workers = workers
        self.worker_cpu = 0.0
        self.chosen: dict[int, Setting] = {}
        self._inner: list[dict[str, float]] = []

    @property
    def inner(self) -> pd.DataFrame:
        """Every inner score: outer year, inner year, setting (its place in the grid), n, MAE."""
        return pd.DataFrame(self._inner, columns=list(INNER_COLUMNS))

    def __call__(self, train: pd.DataFrame, valid: pd.DataFrame) -> pd.Series:
        return self.make(self.choose(train, _outer_year(valid)))(train, valid)

    def choose(self, train: pd.DataFrame, year: int) -> Setting:
        """The setting for `year`, scored on its three inner years inside `train`; needs no row
        of `year` itself, so the final fit chooses for the year after the data (D-082)."""
        if (pd.to_datetime(train["target_day"]).dt.year >= year).any():
            raise ValueError(f"training rows reach {year}, the year being chosen for")
        exam = exam_mask(train)
        splits = []
        for fold in inner_folds(year):
            fit_mask, score_mask = fold_masks(train, fold)
            scored = train[score_mask & exam]
            if not scored.empty:
                splits.append((fold.year, train[fit_mask], scored))
        if not splits:
            raise NoInnerRowsError(f"no_inner_rows: {year}")
        jobs = [
            (self.make(setting), fit, scored) for setting in self.grid for _, fit, scored in splits
        ]
        results = iter(self._run(jobs))
        means = []
        for place, _setting in enumerate(self.grid):
            maes = []
            for inner_year, _fit, scored in splits:
                yhat, _cpu = next(results)
                mae = float(np.mean(np.abs(yhat - scored["label"].to_numpy(float))))
                maes.append(mae)
                self._inner.append(
                    {
                        "year": year,
                        "inner_year": inner_year,
                        "setting": place,
                        "n": len(scored),
                        "mae": mae,
                    }
                )
            means.append(float(np.mean(maes)))
        best = self.grid[int(np.argmin(means))]
        self.chosen[year] = best
        return best

    def _run(
        self, jobs: list[tuple[Forecaster, pd.DataFrame, pd.DataFrame]]
    ) -> list[tuple[np.ndarray, float]]:
        """Every job's result, in the jobs' order, here or in `workers` fresh processes."""
        if self.workers == 1:
            return [forecast_job(*job) for job in jobs]
        spawn = multiprocessing.get_context("spawn")
        with ProcessPoolExecutor(self.workers, mp_context=spawn) as pool:
            out = list(pool.map(forecast_job, *zip(*jobs, strict=True)))
        self.worker_cpu += sum(cpu for _, cpu in out)
        return out


def ridge_at(setting: Setting) -> Pipeline:
    """The Ridge pipeline for one of D-072's settings."""
    return ridge(alpha=setting["alpha"])


def forest_at(setting: Setting) -> Pipeline:
    """The forest pipeline for one of D-072's settings: 300 trees, the fixed seed."""
    return forest(
        n_estimators=FOREST_TREES,
        min_samples_leaf=int(setting["min_samples_leaf"]),
        max_features=setting["max_features"],
    )


def xgb_at(setting: Setting) -> Pipeline:
    """The XGBoost pipeline for one of D-074's settings: rate 0.05, 80% of columns, the seed."""
    return xgb(
        n_estimators=int(setting["n_estimators"]),
        max_depth=int(setting["max_depth"]),
        min_child_weight=int(setting["min_child_weight"]),
    )


def lgbm_at(setting: Setting) -> Pipeline:
    """The LightGBM pipeline for one of D-074's settings: rate 0.05, 80% of columns, the seed."""
    return lgbm(
        n_estimators=int(setting["n_estimators"]),
        num_leaves=int(setting["num_leaves"]),
        min_data_in_leaf=int(setting["min_data_in_leaf"]),
    )


def lstm_at(inputs: pd.DataFrame, setting: Setting) -> LSTMForecaster:
    """The LSTM for one of D-075's settings: windows from `inputs`, D-075's training."""
    return LSTMForecaster(inputs, window=int(setting["window"]), hidden=int(setting["hidden"]))


def tcn_at(inputs: pd.DataFrame, setting: Setting) -> TCNForecaster:
    """The TCN for one of D-076's settings: windows from `inputs`, the LSTM's training."""
    return TCNForecaster(inputs, window=int(setting["window"]), channels=int(setting["channels"]))


def tuned_ridge() -> Tuned:
    """Ridge over D-072's 13 alphas."""
    return Tuned(RIDGE_GRID, lambda s: forecaster(lambda: ridge_at(s)))


def tuned_forest() -> Tuned:
    """Random Forest over D-072's 20 settings."""
    return Tuned(FOREST_GRID, lambda s: forecaster(lambda: forest_at(s)))


def tuned_xgb() -> Tuned:
    """XGBoost over D-074's 27 settings."""
    return Tuned(XGB_GRID, lambda s: forecaster(lambda: xgb_at(s)))


def tuned_lgbm() -> Tuned:
    """LightGBM over D-074's 27 settings."""
    return Tuned(LGBM_GRID, lambda s: forecaster(lambda: lgbm_at(s)))


def tuned_lstm(inputs: pd.DataFrame) -> Tuned:
    """The LSTM over D-075's 9 settings, six single-thread fits at a time."""
    return Tuned(LSTM_GRID, partial(lstm_at, inputs), workers=LSTM_WORKERS)


def tuned_tcn(inputs: pd.DataFrame) -> Tuned:
    """The TCN over D-076's 9 settings, six single-thread fits at a time, as the LSTM."""
    return Tuned(TCN_GRID, partial(tcn_at, inputs), workers=LSTM_WORKERS)

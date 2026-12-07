"""Nested tuning in time (#24, T18; D-072).

The tuned forecaster gets only the outer fold's training rows. It scores each setting on the
three years before the outer year (each trained on every year before it, with the gap day),
picks the lowest mean MAE, and refits that setting on all the training rows. The tests use
constant forecasters, whose MAE on any rows is known exactly.
"""

import time
from dataclasses import dataclass
from datetime import date
from typing import Any

import numpy as np
import pandas as pd
import pytest

from airwatch.training import tuning
from airwatch.training.baselines import persistence
from airwatch.training.cv import Forecaster, cross_validate
from airwatch.training.models import SEED, forecaster, ridge
from airwatch.training.sequence import LSTMForecaster, TCNForecaster, inputs_from
from airwatch.training.tuning import (
    BOOST_COLUMNS,
    BOOST_RATE,
    FOREST_GRID,
    FOREST_TREES,
    INNER_YEARS,
    LGBM_GRID,
    LSTM_GRID,
    LSTM_WORKERS,
    RIDGE_GRID,
    TCN_GRID,
    XGB_GRID,
    NoInnerRowsError,
    Setting,
    Tuned,
    forest_at,
    inner_folds,
    lgbm_at,
    lstm_at,
    ridge_at,
    tcn_at,
    tuned_forest,
    tuned_lgbm,
    tuned_lstm,
    tuned_ridge,
    tuned_tcn,
    tuned_xgb,
    xgb_at,
)
from tests.unit.training.test_models import frame
from tests.unit.training.test_sequence import daily


def days_table(first: int, last: int, label_by_year: dict[int, float]) -> pd.DataFrame:
    days = pd.date_range(f"{first}-01-01", f"{last}-12-31", freq="D")
    out = pd.DataFrame({"target_day": days})
    out["label"] = out["target_day"].dt.year.map(label_by_year).astype(float)
    out["pm_mean_d1"] = 5.0
    return out


def constant(setting: Setting) -> Forecaster:
    def fn(_train: pd.DataFrame, valid: pd.DataFrame) -> pd.Series:
        return pd.Series(setting["c"], index=valid.index, dtype=float)

    return fn


GRID = ({"c": 10.0}, {"c": 50.0}, {"c": 100.0})


@dataclass(frozen=True)
class Constant:
    """A constant forecaster that pickles, for the worker processes (D-075)."""

    c: float

    def __call__(self, _train: pd.DataFrame, valid: pd.DataFrame) -> pd.Series:
        return pd.Series(self.c, index=valid.index, dtype=float)


def make_constant(setting: Setting) -> Forecaster:
    return Constant(setting["c"])


def test_the_inner_folds_are_the_three_years_before_with_the_gap_day() -> None:
    inner = inner_folds(2019)
    assert INNER_YEARS == 3
    assert [f.year for f in inner] == [2016, 2017, 2018]
    for f in inner:
        assert f.train_first == date(2009, 1, 1)
        assert f.train_last == date(f.year - 1, 12, 30)
        assert (f.valid_first, f.valid_last) == (date(f.year, 1, 1), date(f.year, 12, 31))


def test_the_outer_years_labels_never_help_choose() -> None:
    """2016-2018 say 28 (10 is off by 18, 50 by 22); 2019 says 50. Scored with 2019 as well, 50
    would win (16.5 against 23.5): the choice stays 10."""
    labels = dict.fromkeys(range(2009, 2016), 100.0) | {2016: 28.0, 2017: 28.0, 2018: 28.0}
    table = days_table(2009, 2019, labels | {2019: 50.0})
    tuned = Tuned(GRID, constant)
    cross_validate(table, {"persistence": persistence, "tuned": tuned})
    assert tuned.chosen[2019] == {"c": 10.0}


def test_only_the_three_inner_years_are_scored() -> None:
    """Years before the inner ones say 100; they train, but never score a setting."""
    labels = dict.fromkeys(range(2009, 2016), 100.0) | {2016: 50.0, 2017: 50.0, 2018: 50.0}
    table = days_table(2009, 2018, labels)
    train = table[table["target_day"] <= "2018-12-30"]
    tuned = Tuned(GRID, constant)
    tuned(train, days_table(2019, 2019, {2019: 0.0}))
    assert tuned.chosen[2019] == {"c": 50.0}
    scored = tuned.inner[tuned.inner["year"] == 2019]
    assert sorted(scored["inner_year"].unique()) == [2016, 2017, 2018]


def test_choose_picks_a_year_with_none_of_its_rows() -> None:
    """D-082: the final fit chooses for 2025 with no 2025 row; the same choice and scores as a
    CV call for that year."""
    labels = dict.fromkeys(range(2009, 2016), 100.0) | {2016: 50.0, 2017: 50.0, 2018: 50.0}
    train = days_table(2009, 2018, labels)
    train = train[train["target_day"] <= "2018-12-30"]
    alone = Tuned(GRID, constant)
    assert alone.choose(train, 2019) == {"c": 50.0}
    assert alone.chosen == {2019: {"c": 50.0}}
    called = Tuned(GRID, constant)
    called(train, days_table(2019, 2019, {2019: 0.0}))
    pd.testing.assert_frame_equal(alone.inner, called.inner)


def test_choose_refuses_training_rows_from_the_year_or_after() -> None:
    train = days_table(2009, 2019, dict.fromkeys(range(2009, 2020), 50.0))
    with pytest.raises(ValueError, match=r"^training rows reach 2019, the year being chosen for$"):
        Tuned(GRID, constant).choose(train, 2019)


def test_an_exact_tie_goes_to_the_first_setting_in_the_grid() -> None:
    """Labels of 30 are 20 from both 10 and 50: the first wins (most regularised first)."""
    labels = dict.fromkeys(range(2009, 2019), 30.0)
    train = days_table(2009, 2018, labels)
    train = train[train["target_day"] <= "2018-12-30"]
    tuned = Tuned(GRID, constant)
    tuned(train, days_table(2019, 2019, {2019: 0.0}))
    assert tuned.chosen[2019] == {"c": 10.0}
    tuned_reversed = Tuned(GRID[::-1], constant)
    tuned_reversed(train, days_table(2019, 2019, {2019: 0.0}))
    assert tuned_reversed.chosen[2019] == {"c": 50.0}


def test_inner_rows_without_a_persistence_forecast_dont_score() -> None:
    """As in the outer exam (D-065): 2018's rows lack D-1, so they can't pull the choice to 50,
    which they would if scored (2016-2017 say 28: 10 is off by 18, 50 by 22)."""
    labels = dict.fromkeys(range(2009, 2018), 28.0) | {2018: 1000.0}
    train = days_table(2009, 2018, labels)
    train.loc[train["target_day"].dt.year == 2018, "pm_mean_d1"] = np.nan
    train = train[train["target_day"] <= "2018-12-30"]
    tuned = Tuned(GRID, constant)
    tuned(train, days_table(2019, 2019, {2019: 0.0}))
    assert tuned.chosen[2019] == {"c": 10.0}


def test_the_chosen_setting_is_refitted_on_every_training_row() -> None:
    seen: list[tuple[float, int]] = []

    def recording(setting: Setting) -> Forecaster:
        def fn(train: pd.DataFrame, valid: pd.DataFrame) -> pd.Series:
            seen.append((setting["c"], len(train)))
            return pd.Series(setting["c"], index=valid.index, dtype=float)

        return fn

    train = days_table(2009, 2018, dict.fromkeys(range(2009, 2019), 10.0))
    train = train[train["target_day"] <= "2018-12-30"]
    valid = days_table(2019, 2019, {2019: 0.0})
    out = Tuned(GRID, recording)(train, valid)
    assert seen[-1] == (10.0, len(train))
    assert out.index.equals(valid.index)
    assert (out == 10.0).all()
    assert len(seen) == len(GRID) * INNER_YEARS + 1


def test_no_inner_rows_is_refused() -> None:
    train = days_table(2009, 2015, dict.fromkeys(range(2009, 2016), 10.0))
    with pytest.raises(NoInnerRowsError, match="no_inner_rows: 2019"):
        Tuned(GRID, constant)(train, days_table(2019, 2019, {2019: 0.0}))


def test_every_settings_inner_score_is_kept() -> None:
    labels = dict.fromkeys(range(2009, 2019), 10.0)
    train = days_table(2009, 2018, labels)
    train = train[train["target_day"] <= "2018-12-30"]
    tuned = Tuned(GRID, constant)
    tuned(train, days_table(2019, 2019, {2019: 0.0}))
    assert list(tuned.inner.columns) == ["year", "inner_year", "setting", "n", "mae"]
    assert sorted(set(tuned.inner["n"])) == [364, 365, 366]
    means = tuned.inner.groupby("setting")["mae"].mean()
    np.testing.assert_allclose(means.sort_index().to_numpy(), [0.0, 40.0, 90.0])


def test_the_grids_are_d072s_most_regularised_first() -> None:
    alphas = [s["alpha"] for s in RIDGE_GRID]
    np.testing.assert_allclose(alphas, [10 ** (e / 2) for e in range(6, -7, -1)])
    assert len(alphas) == 13
    assert FOREST_TREES == 300
    assert [(s["min_samples_leaf"], s["max_features"]) for s in FOREST_GRID] == [
        (leaf, f) for leaf in (20, 10, 5, 3, 1) for f in (0.33, 0.5, 0.75, 1.0)
    ]


def test_forecasts_are_matched_to_their_rows_by_index() -> None:
    """A perfect forecaster that returns its rows in reverse order still scores 0, so it wins."""

    def make(setting: Setting) -> Forecaster:
        def fn(_train: pd.DataFrame, valid: pd.DataFrame) -> pd.Series:
            if setting["c"] == 0:
                return valid["label"].iloc[::-1]
            return pd.Series(setting["c"], index=valid.index, dtype=float)

        return fn

    train = days_table(2009, 2018, dict.fromkeys(range(2009, 2019), 0.0))
    train["label"] = (train.index % 50).astype(float)
    train = train[train["target_day"] <= "2018-12-30"]
    tuned = Tuned(({"c": 25.0}, {"c": 0.0}), make)
    tuned(train, days_table(2019, 2019, {2019: 0.0}))
    assert tuned.chosen[2019] == {"c": 0.0}


def test_rows_to_forecast_from_two_years_are_refused() -> None:
    valid = days_table(2019, 2020, {2019: 0.0, 2020: 0.0})
    train = days_table(2009, 2018, dict.fromkeys(range(2009, 2019), 10.0))
    with pytest.raises(ValueError, match="span 2 years, not one"):
        Tuned(GRID, constant)(train, valid)


def test_the_settings_reach_the_pipelines() -> None:
    assert ridge_at({"alpha": 3.0}).named_steps["model"].alpha == 3.0
    model = forest_at({"min_samples_leaf": 5.0, "max_features": 0.5}).named_steps["model"]
    assert (model.n_estimators, model.min_samples_leaf, model.max_features) == (300, 5, 0.5)
    assert isinstance(model.min_samples_leaf, int)
    assert model.random_state == SEED


def test_the_tuned_models_search_d072s_grids_with_their_pipelines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ridge is fitted for real (it's cheap). The forest goes through a stand-in that records
    its builder's arguments: two 300-tree forests on every core inside 12 test workers were the
    slow part (#178). What `forest` builds is tested in test_models.py."""
    assert tuned_ridge().grid == RIDGE_GRID
    assert tuned_forest().grid == FOREST_GRID
    train, valid = frame(300, 31), frame(30, 32)
    s = RIDGE_GRID[4]
    np.testing.assert_allclose(
        tuned_ridge().make(s)(train, valid),
        forecaster(lambda: ridge(alpha=s["alpha"]))(train, valid),
    )
    calls: list[dict[str, float]] = []

    def stand_in(**kwargs: float) -> object:
        calls.append(kwargs)
        return ridge(alpha=1.0)

    monkeypatch.setattr(tuning, "forest", stand_in)
    out = tuned_forest().make(FOREST_GRID[1])(train, valid)
    assert out.index.equals(valid.index)
    assert calls == [{"n_estimators": 300, "min_samples_leaf": 20, "max_features": 0.5}]


def test_the_boosted_grids_are_d074s_most_regularised_first() -> None:
    """Smaller trees, then more rows per leaf, then fewer trees first: 27 settings each."""
    assert (BOOST_RATE, BOOST_COLUMNS) == (0.05, 0.8)
    assert [(s["max_depth"], s["min_child_weight"], s["n_estimators"]) for s in XGB_GRID] == [
        (d, m, n) for d in (3, 5, 7) for m in (50, 20, 5) for n in (150, 500, 1500)
    ]
    assert [(s["num_leaves"], s["min_data_in_leaf"], s["n_estimators"]) for s in LGBM_GRID] == [
        (leaves, m, n) for leaves in (8, 32, 128) for m in (50, 20, 5) for n in (150, 500, 1500)
    ]


def test_the_boosted_settings_reach_the_pipelines() -> None:
    model = xgb_at({"max_depth": 5.0, "min_child_weight": 20.0, "n_estimators": 500.0})
    got = model.named_steps["model"].get_params()
    assert (got["max_depth"], got["min_child_weight"], got["n_estimators"]) == (5, 20, 500)
    assert all(isinstance(got[k], int) for k in ("max_depth", "n_estimators"))
    assert (got["learning_rate"], got["colsample_bytree"], got["random_state"]) == (
        0.05,
        0.8,
        SEED,
    )
    model = lgbm_at({"num_leaves": 32.0, "min_data_in_leaf": 20.0, "n_estimators": 500.0})
    got = model.named_steps["model"].get_params()
    assert (got["num_leaves"], got["min_child_samples"], got["n_estimators"]) == (32, 20, 500)
    assert all(isinstance(got[k], int) for k in ("num_leaves", "min_child_samples", "n_estimators"))
    assert (got["learning_rate"], got["colsample_bytree"], got["random_state"]) == (
        0.05,
        0.8,
        SEED,
    )


def test_the_tuned_boosted_models_search_d074s_grids_with_their_pipelines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each tuned model builds its pipeline from the setting it's given. A stand-in records the
    builder's arguments and fits a cheap Ridge: fitting the real models on every core inside
    12 test workers took 10 s (#178). What those builders make is tested above and in
    test_models.py."""
    assert tuned_xgb().grid == XGB_GRID
    assert tuned_lgbm().grid == LGBM_GRID
    train, valid = frame(300, 33), frame(30, 34)
    calls: list[tuple[str, dict[str, int]]] = []

    def stand_in(name: str) -> object:
        def build(**kwargs: int) -> object:
            calls.append((name, kwargs))
            return ridge(alpha=1.0)

        return build

    monkeypatch.setattr(tuning, "xgb", stand_in("xgb"))
    monkeypatch.setattr(tuning, "lgbm", stand_in("lgbm"))
    out = tuned_xgb().make(XGB_GRID[3])(train, valid)
    assert out.index.equals(valid.index)
    tuned_lgbm().make(LGBM_GRID[21])(train, valid)
    assert calls == [
        ("xgb", {"n_estimators": 150, "max_depth": 3, "min_child_weight": 20}),
        ("lgbm", {"n_estimators": 150, "num_leaves": 128, "min_data_in_leaf": 20}),
    ]


def test_the_lstm_grid_is_d075s_shortest_and_smallest_first() -> None:
    """Window 7, 14, 28 days by memory 16, 32, 64: on a tie the simplest wins."""
    expected = [{"window": w, "hidden": h} for w in (7, 14, 28) for h in (16, 32, 64)]
    assert list(LSTM_GRID) == expected
    assert LSTM_GRID[0] == {"window": 7, "hidden": 16}


def test_the_lstm_settings_reach_the_forecaster_with_d075s_training() -> None:
    inputs = inputs_from(daily("2018-01-01", "2018-01-10"))
    fn = lstm_at(inputs, {"window": 14.0, "hidden": 64.0})
    assert isinstance(fn, LSTMForecaster)
    assert (fn.window, fn.hidden) == (14, 64)
    assert isinstance(fn.window, int)
    assert (fn.max_epochs, fn.patience, fn.seed) == (100, 10, SEED)
    pd.testing.assert_frame_equal(fn.inputs, inputs)


def test_the_tuned_lstm_searches_d075s_grid_six_wide() -> None:
    inputs = inputs_from(daily("2018-01-01", "2018-01-10"))
    tuned = tuned_lstm(inputs)
    assert tuned.grid == LSTM_GRID
    assert tuned.workers == LSTM_WORKERS == 6
    fn = tuned.make(LSTM_GRID[7])
    assert isinstance(fn, LSTMForecaster)
    assert (fn.window, fn.hidden) == (28, 32)


def test_the_tcn_grid_is_d076s_shortest_and_smallest_first() -> None:
    """Window 7, 14, 28 days (the LSTM's) by 8, 16, 32 channels: on a tie the simplest wins."""
    expected = [{"window": w, "channels": c} for w in (7, 14, 28) for c in (8, 16, 32)]
    assert list(TCN_GRID) == expected


def test_the_tcn_settings_reach_the_forecaster_with_the_lstms_training() -> None:
    inputs = inputs_from(daily("2018-01-01", "2018-01-10"))
    fn = tcn_at(inputs, {"window": 14.0, "channels": 32.0})
    assert isinstance(fn, TCNForecaster)
    assert (fn.window, fn.channels) == (14, 32)
    assert isinstance(fn.channels, int)
    assert (fn.max_epochs, fn.patience, fn.seed) == (100, 10, SEED)
    pd.testing.assert_frame_equal(fn.inputs, inputs)


def test_the_tuned_tcn_searches_d076s_grid_six_wide() -> None:
    inputs = inputs_from(daily("2018-01-01", "2018-01-10"))
    tuned = tuned_tcn(inputs)
    assert tuned.grid == TCN_GRID
    assert tuned.workers == LSTM_WORKERS
    fn = tuned.make(TCN_GRID[7])
    assert isinstance(fn, TCNForecaster)
    assert (fn.window, fn.channels) == (28, 16)


def test_tuning_runs_in_this_process_unless_asked() -> None:
    assert Tuned(GRID, constant).workers == 1


def test_a_jobs_cpu_time_is_its_own(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = iter([1.0, 3.5])
    monkeypatch.setattr(time, "process_time", lambda: next(clock))
    valid = days_table(2019, 2019, {2019: 0.0})
    yhat, cpu = tuning.forecast_job(Constant(4.0), valid, valid)
    assert cpu == 2.5
    np.testing.assert_array_equal(yhat, np.full(len(valid), 4.0))


@pytest.mark.lstm
def test_tuning_six_wide_gives_the_same_scores_choice_and_forecasts() -> None:
    """Worker processes change where a fit runs, never its result (D-075)."""
    labels = dict.fromkeys(range(2009, 2016), 100.0) | {2016: 28.0, 2017: 60.0, 2018: 28.0}
    train = days_table(2009, 2018, labels)
    train = train[train["target_day"] <= "2018-12-30"]
    valid = days_table(2019, 2019, {2019: 0.0})
    alone, pooled = Tuned(GRID, make_constant), Tuned(GRID, make_constant, workers=2)
    pd.testing.assert_series_equal(pooled(train, valid), alone(train, valid))
    pd.testing.assert_frame_equal(pooled.inner, alone.inner)
    assert pooled.chosen == alone.chosen == {2019: {"c": 50.0}}
    assert alone.worker_cpu == 0.0


def test_the_pool_starts_fresh_processes_and_sums_their_cpu(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A stand-in for the process pool records how it is started and runs the jobs here; each
    job reports 1.5 CPU seconds. Two outer years add up (D-075)."""
    started: list[tuple[int, str]] = []

    class Pool:
        def __init__(self, max_workers: int, mp_context: Any) -> None:
            started.append((max_workers, mp_context.get_start_method()))

        def __enter__(self) -> "Pool":
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def map(self, fn: Any, *columns: Any) -> Any:
            return map(fn, *columns)

    def job(fn: Forecaster, fit: pd.DataFrame, scored: pd.DataFrame) -> tuple[np.ndarray, float]:
        return fn(fit, scored).to_numpy(float), 1.5

    monkeypatch.setattr(tuning, "ProcessPoolExecutor", Pool)
    monkeypatch.setattr(tuning, "forecast_job", job)
    labels = dict.fromkeys(range(2009, 2021), 30.0)
    tuned = Tuned(GRID, make_constant, workers=3)
    for year in (2019, 2020):
        train = days_table(2009, year - 1, labels)
        tuned(train[train["target_day"] <= f"{year - 1}-12-30"], days_table(year, year, labels))
    assert started == [(3, "spawn"), (3, "spawn")]
    assert tuned.worker_cpu == 1.5 * len(GRID) * INNER_YEARS * 2

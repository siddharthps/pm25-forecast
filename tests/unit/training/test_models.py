"""Ridge, Random Forest, XGBoost and LightGBM as CV forecasters (#24, #25; D-062, D-072, D-074).

Both read exactly the 21 D-062 features. Ridge gets blanks filled with the training rows'
medians (plus a "was blank" flag), every number scaled, and the monitor and the day of week
one-hot encoded. The forest takes blanks as they are, needs no scaling, and reads the monitor
as a category code, as do XGBoost and LightGBM (D-074). Everything is fitted on the training
rows only, so a forecast never depends on the rows being scored. The tree models' seeds are
fixed, and a rerun on any number of cores gives the same forecasts.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import pandas as pd
import pytest

from airwatch.features.build import FEATURE_COLUMNS
from airwatch.training import models
from airwatch.training.models import FEATURES, forecaster, forest, lgbm, ridge, xgb

if TYPE_CHECKING:
    from sklearn.pipeline import Pipeline

MONITORS = ("040130019", "040131003", "040134003")
NUMERIC = [c for c in FEATURE_COLUMNS if c != "monitor"]


def frame(n: int, seed: int, monitors: tuple[str, ...] = MONITORS) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    out = pd.DataFrame({c: rng.normal(10, 3, n) for c in NUMERIC})
    out["day_of_week"] = rng.integers(0, 7, n)
    out["fireworks_day"] = 0
    out["pm_hours_d1"] = 24
    out["monitor"] = pd.Categorical(rng.choice(monitors, n), categories=MONITORS)
    out["label"] = rng.normal(10, 3, n)
    out["target_day"] = pd.Timestamp("2018-01-01")
    return out


def small_forest() -> Pipeline:
    return forest(n_estimators=10, min_samples_leaf=2, max_features=0.5, n_jobs=1)


def ridge_1() -> Pipeline:
    return ridge(alpha=1.0)


def small_xgb(seed: int = models.SEED, n_jobs: int = 1, trees: int = 100) -> Pipeline:
    """One core unless a test is about cores: 12 workers each on every core starve each other."""
    return xgb(
        n_estimators=trees,
        max_depth=3,
        min_child_weight=5,
        seed=seed,
        n_jobs=n_jobs,
    )


def small_lgbm(seed: int = models.SEED, n_jobs: int = 1, trees: int = 100) -> Pipeline:
    return lgbm(
        n_estimators=trees,
        num_leaves=8,
        min_data_in_leaf=5,
        seed=seed,
        n_jobs=n_jobs,
    )


MAKERS = [ridge_1, small_forest, small_xgb, small_lgbm]
IDS = ["ridge", "forest", "xgboost", "lightgbm"]
TREES = [small_forest, small_xgb, small_lgbm]
TREE_IDS = ["forest", "xgboost", "lightgbm"]
BOOSTED = [small_xgb, small_lgbm]
BOOSTED_IDS = ["xgboost", "lightgbm"]


def test_the_models_read_exactly_the_21_d062_features() -> None:
    assert FEATURES == FEATURE_COLUMNS
    assert len(FEATURES) == 21


@pytest.mark.parametrize("make", MAKERS, ids=IDS)
def test_every_row_gets_a_forecast_even_with_blanks(make: object) -> None:
    train, valid = frame(300, 1), frame(40, 2)
    for c in ("pm_mean_d2", "pm_mean_7d", "temp_mean", "cloud_mean"):
        train.loc[train.index[::5], c] = np.nan
        valid.loc[valid.index[::3], c] = np.nan
    valid.index = valid.index + 1000
    out = forecaster(make)(train, valid)  # type: ignore[arg-type]
    assert out.index.equals(valid.index)
    assert out.notna().all()


@pytest.mark.parametrize("make", MAKERS, ids=IDS)
def test_a_forecast_never_depends_on_the_rows_being_scored(make: object) -> None:
    """Fitted on the training rows only: alone, in either half, in reverse order or with any
    label, a row's forecast is the same. Six fits, not one per row (#178)."""
    train, valid = frame(300, 3), frame(30, 4)
    fn = forecaster(make)  # type: ignore[arg-type]
    together = fn(train, valid)
    halves = pd.concat([fn(train, valid.iloc[:15]), fn(train, valid.iloc[15:])])
    backwards = fn(train, valid.iloc[::-1]).loc[valid.index]
    alone = fn(train, valid.iloc[[7]])
    relabelled = fn(train, valid.assign(label=1e6, target_day=pd.Timestamp("2024-06-01")))
    for other in (halves, backwards, relabelled):
        np.testing.assert_allclose(other.to_numpy(), together.to_numpy())
    np.testing.assert_allclose(alone.to_numpy(), together.iloc[[7]].to_numpy())


@pytest.mark.parametrize("make", MAKERS, ids=IDS)
def test_a_monitor_unseen_in_training_still_gets_a_forecast(make: object) -> None:
    train = frame(300, 5, monitors=MONITORS[:2])
    valid = frame(10, 6, monitors=MONITORS[2:])
    assert forecaster(make)(train, valid).notna().all()  # type: ignore[arg-type]


def test_ridge_learns_each_monitors_own_level() -> None:
    """Labels 10, 20, 30 by monitor and pure noise otherwise: only the monitor can explain them."""
    train, valid = frame(600, 7), frame(60, 8)
    level = {m: 10.0 * (i + 1) for i, m in enumerate(MONITORS)}
    train["label"] = train["monitor"].map(level).astype(float)
    out = forecaster(lambda: ridge(alpha=0.01))(train, valid)
    expected = valid["monitor"].map(level).astype(float)
    np.testing.assert_allclose(out.to_numpy(), expected.to_numpy(), atol=0.5)


def test_ridge_learns_a_day_of_week_pattern_that_is_not_a_straight_line() -> None:
    """High at the weekend ends (0 and 6), low midweek: a single slope can't fit it."""
    train, valid = frame(700, 9), frame(70, 10)
    shape = {0: 20.0, 1: 12.0, 2: 10.0, 3: 10.0, 4: 10.0, 5: 12.0, 6: 20.0}
    train["label"] = train["day_of_week"].map(shape)
    out = forecaster(lambda: ridge(alpha=0.01))(train, valid)
    np.testing.assert_allclose(out.to_numpy(), valid["day_of_week"].map(shape), atol=0.5)


def test_ridge_forecasts_dont_depend_on_a_features_units() -> None:
    """Scaled before the penalty: pressure in hPa or in Pa gives the same forecasts."""
    train, valid = frame(300, 11), frame(30, 12)
    train["label"] = 0.5 * train["pressure_mean"] + train["temp_mean"]
    fn = forecaster(lambda: ridge(alpha=50.0))
    hpa = fn(train, valid)
    pa = fn(
        train.assign(pressure_mean=train["pressure_mean"] * 1000),
        valid.assign(pressure_mean=valid["pressure_mean"] * 1000),
    )
    np.testing.assert_allclose(pa.to_numpy(), hpa.to_numpy(), rtol=1e-6)


def test_ridges_settings_reach_the_model() -> None:
    assert ridge(alpha=3.5).named_steps["model"].alpha == 3.5


def test_the_forests_settings_reach_the_model() -> None:
    model = forest(n_estimators=7, min_samples_leaf=4, max_features=0.3).named_steps["model"]
    assert (model.n_estimators, model.min_samples_leaf, model.max_features) == (7, 4, 0.3)
    assert model.random_state == models.SEED


def _forest_forecasts(n_jobs: int, seed: int = models.SEED) -> np.ndarray:
    train, valid = frame(300, 13), frame(30, 14)
    make = lambda: forest(  # noqa: E731
        n_estimators=10, min_samples_leaf=2, max_features=0.5, seed=seed, n_jobs=n_jobs
    )
    return forecaster(make)(train, valid).to_numpy()


def test_the_forest_reproduces_with_its_seed() -> None:
    """Bit for bit on the same core count. Across core counts the trees' forecasts are summed in
    another order, which moves the last digit (about 4e-15 measured), so: within 1e-12."""
    one = _forest_forecasts(n_jobs=1)
    np.testing.assert_array_equal(_forest_forecasts(n_jobs=1), one)
    np.testing.assert_allclose(_forest_forecasts(n_jobs=2), one, rtol=1e-12, atol=0)
    assert not np.allclose(_forest_forecasts(n_jobs=1, seed=models.SEED + 1), one)


def test_ridge_learns_from_the_numeric_inputs() -> None:
    train, valid = frame(400, 15), frame(40, 16)
    train["label"] = 2.0 * train["temp_mean"] - train["wind_speed_mean"]
    out = forecaster(lambda: ridge(alpha=0.01))(train, valid)
    expected = 2.0 * valid["temp_mean"] - valid["wind_speed_mean"]
    np.testing.assert_allclose(out.to_numpy(), expected.to_numpy(), atol=0.5)


def test_ridge_learns_what_a_blank_says() -> None:
    """Rows with a blank temperature run 20 higher: only the "was blank" flag can tell."""
    train, valid = frame(600, 17), frame(60, 18)
    blank = train.index[::3]
    train.loc[blank, "temp_mean"] = np.nan
    train["label"] = 10.0
    train.loc[blank, "label"] = 30.0
    valid.loc[valid.index[::2], "temp_mean"] = np.nan
    out = forecaster(lambda: ridge(alpha=0.01))(train, valid)
    expected = np.where(valid["temp_mean"].isna(), 30.0, 10.0)
    np.testing.assert_allclose(out.to_numpy(), expected, atol=0.5)


def test_ridge_fills_a_blank_with_the_training_rows_median() -> None:
    train = frame(301, 19)
    train.loc[train.index[:20], "temp_mean"] = 1000.0
    train.loc[train.index[20:60], "temp_mean"] = np.nan
    model = ridge(alpha=1.0).fit(train[list(FEATURES)], train["label"])
    prepare = model.named_steps["prepare"]
    assert set(prepare.named_transformers_) >= {"numbers", "categories"}
    imputer = prepare.named_transformers_["numbers"].named_steps["simpleimputer"]
    numbers = [c for c in FEATURES if c not in ("monitor", "day_of_week")]
    filled = imputer.statistics_[numbers.index("temp_mean")]
    assert filled == pytest.approx(train["temp_mean"].median())
    assert filled != pytest.approx(train["temp_mean"].mean())


def test_the_forest_learns_from_the_numeric_inputs() -> None:
    train, valid = frame(600, 21), frame(60, 22)
    train["label"] = np.where(train["temp_mean"] > 10, 30.0, 10.0)
    make = lambda: forest(n_estimators=30, min_samples_leaf=2, max_features=1.0)  # noqa: E731
    out = forecaster(make)(train, valid)
    expected = np.where(valid["temp_mean"] > 10, 30.0, 10.0)
    assert np.mean(np.abs(out.to_numpy() - expected)) < 2.0


@pytest.mark.parametrize("make", TREES, ids=TREE_IDS)
def test_the_tree_models_code_an_unseen_monitor_as_minus_1(make: object) -> None:
    train = frame(300, 23, monitors=MONITORS[:2])
    valid = frame(10, 24, monitors=MONITORS[2:])
    model = make().fit(train[list(FEATURES)], train["label"])  # type: ignore[operator]
    encoder = model.named_steps["prepare"].named_transformers_["categories"]
    assert (encoder.transform(valid[["monitor"]]) == models.UNSEEN).all()


def test_the_forest_uses_every_core_unless_told() -> None:
    every = forest(n_estimators=7, min_samples_leaf=4, max_features=0.3)
    assert every.named_steps["model"].n_jobs == -1
    one = forest(n_estimators=7, min_samples_leaf=4, max_features=0.3, n_jobs=3)
    assert one.named_steps["model"].n_jobs == 3


def test_xgboosts_settings_reach_the_model() -> None:
    model = xgb(
        n_estimators=7,
        max_depth=4,
        min_child_weight=9,
    ).named_steps["model"]
    got = model.get_params()
    assert (got["n_estimators"], got["max_depth"], got["min_child_weight"]) == (7, 4, 9)
    assert (got["learning_rate"], got["colsample_bytree"]) == (0.05, 0.8)
    assert got["subsample"] == 1.0
    assert got["tree_method"] == "hist"
    assert got["random_state"] == models.SEED
    assert got["n_jobs"] == -1


def test_lightgbms_settings_reach_the_model() -> None:
    model = lgbm(
        n_estimators=7,
        num_leaves=16,
        min_data_in_leaf=9,
    ).named_steps["model"]
    got = model.get_params()
    assert (got["n_estimators"], got["num_leaves"], got["min_child_samples"]) == (7, 16, 9)
    assert (got["learning_rate"], got["colsample_bytree"]) == (0.05, 0.8)
    assert (got["subsample"], got["subsample_freq"]) == (1.0, 0)
    assert got["max_depth"] == -1
    assert got["deterministic"] is True
    assert got["force_row_wise"] is True
    assert got["random_state"] == models.SEED
    assert got["n_jobs"] == -1
    assert got["verbose"] == -1


@pytest.mark.parametrize("make", BOOSTED, ids=BOOSTED_IDS)
def test_the_boosted_models_reproduce_with_their_seed_on_any_core_count(make: object) -> None:
    """Column sampling is seeded, and no row sampling (D-074): bit for bit on 1, 2 or 4 cores.
    XGBoost's row sampling moved forecasts with the core count (up to 0.87, 2026-12-03)."""
    train, valid = frame(400, 41), frame(40, 42)

    def run(seed: int, n_jobs: int) -> np.ndarray:
        fn = forecaster(lambda: make(seed=seed, n_jobs=n_jobs, trees=30))  # type: ignore[operator]
        return fn(train, valid).to_numpy()

    one = run(models.SEED, 1)
    np.testing.assert_array_equal(run(models.SEED, 1), one)
    for n_jobs in (2, 4):
        np.testing.assert_array_equal(run(models.SEED, n_jobs), one)
    assert not np.allclose(run(models.SEED + 1, 1), one)


@pytest.mark.parametrize("make", BOOSTED, ids=BOOSTED_IDS)
def test_the_boosted_models_learn_from_the_numeric_inputs(make: object) -> None:
    train, valid = frame(600, 43), frame(60, 44)
    train["label"] = np.where(train["temp_mean"] > 10, 30.0, 10.0)
    out = forecaster(make)(train, valid)  # type: ignore[arg-type]
    expected = np.where(valid["temp_mean"] > 10, 30.0, 10.0)
    assert np.mean(np.abs(out.to_numpy() - expected)) < 2.0


@pytest.mark.parametrize("make", BOOSTED, ids=BOOSTED_IDS)
def test_the_boosted_models_learn_each_monitors_own_level(make: object) -> None:
    """Labels 10, 20, 30 by monitor: the monitor's code is the only thing that explains them."""
    train, valid = frame(600, 45), frame(60, 46)
    level = {m: 10.0 * (i + 1) for i, m in enumerate(MONITORS)}
    train["label"] = train["monitor"].map(level).astype(float)
    out = forecaster(make)(train, valid)  # type: ignore[arg-type]
    expected = valid["monitor"].map(level).astype(float)
    assert np.mean(np.abs(out.to_numpy() - expected.to_numpy())) < 1.0

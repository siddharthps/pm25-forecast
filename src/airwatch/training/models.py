"""Ridge, Random Forest, XGBoost and LightGBM as CV forecasters (#24, #25; D-062, D-072, D-074).

All four read exactly the 21 D-062 features and are fitted on the fold's training rows only, inside
one scikit-learn pipeline, so CV refits the blank-filling, the scaling and the encoding in every
fold and a forecast never depends on the rows being scored.

- **Ridge:** each blank number is filled with the training rows' median, with a "was blank"
  flag; every number is scaled (mean 0, spread 1), so the penalty treats every weight alike;
  the monitor and the day of week are one-hot encoded, so each gets its own level. A monitor
  unseen in training gets none of the monitor columns.
- **Random Forest:** blanks go in as they are (scikit-learn's trees route them at each split);
  no scaling, which a threshold split doesn't need; the monitor as a category code, -1 when
  unseen. The seed is fixed, so a re-run reproduces the forest on any number of cores.
- **XGBoost and LightGBM (D-074):** prepared as the forest. Each tree samples its columns, never
  its rows: XGBoost's row sampling changes its forecasts with the number of cores. XGBoost grows
  trees level by level (`hist`), LightGBM best leaf first, kept deterministic and quiet.

scikit-learn, XGBoost and LightGBM are imported inside the functions that build a model, as
MLflow is (#23): every test worker imports this module while collecting, and the three cost
about 4 s of the suite's wall time (#178).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

import pandas as pd

from airwatch.features.build import FEATURE_COLUMNS

if TYPE_CHECKING:
    from sklearn.compose import ColumnTransformer
    from sklearn.pipeline import Pipeline

    from airwatch.training.cv import Forecaster

__all__ = [
    "BOOST_COLUMNS",
    "BOOST_RATE",
    "FEATURES",
    "SEED",
    "forecaster",
    "forest",
    "lgbm",
    "prepared",
    "ridge",
    "xgb",
]

FEATURES = FEATURE_COLUMNS
SEED = 20261202
CATEGORIES = ("monitor",)
RIDGE_CATEGORIES = ("monitor", "day_of_week")
UNSEEN = -1
BOOST_RATE = 0.05
BOOST_COLUMNS = 0.8


def prepared() -> ColumnTransformer:
    """Ridge's preparation, also the LSTM's (D-075): blanks filled with the training median and
    flagged, numbers scaled, the monitor and the day of week one-hot (an unseen monitor: none)."""
    from sklearn.compose import ColumnTransformer  # noqa: PLC0415
    from sklearn.impute import SimpleImputer  # noqa: PLC0415
    from sklearn.pipeline import make_pipeline  # noqa: PLC0415
    from sklearn.preprocessing import OneHotEncoder, StandardScaler  # noqa: PLC0415

    numbers = [c for c in FEATURES if c not in RIDGE_CATEGORIES]
    return ColumnTransformer(
        [
            (
                "numbers",
                make_pipeline(
                    SimpleImputer(strategy="median", add_indicator=True), StandardScaler()
                ),
                numbers,
            ),
            ("categories", OneHotEncoder(handle_unknown="ignore"), list(RIDGE_CATEGORIES)),
        ]
    )


def ridge(alpha: float) -> Pipeline:
    from sklearn.linear_model import Ridge  # noqa: PLC0415
    from sklearn.pipeline import Pipeline  # noqa: PLC0415

    return Pipeline([("prepare", prepared()), ("model", Ridge(alpha=alpha))])


def _coded() -> ColumnTransformer:
    """The tree models' preparation: the monitor as a code (-1 when unseen), the rest as is."""
    from sklearn.compose import ColumnTransformer  # noqa: PLC0415
    from sklearn.preprocessing import OrdinalEncoder  # noqa: PLC0415

    return ColumnTransformer(
        [
            (
                "categories",
                OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=UNSEEN),
                list(CATEGORIES),
            )
        ],
        remainder="passthrough",
    )


def forest(
    *,
    n_estimators: int,
    min_samples_leaf: int,
    max_features: float,
    seed: int = SEED,
    n_jobs: int = -1,
) -> Pipeline:
    from sklearn.ensemble import RandomForestRegressor  # noqa: PLC0415
    from sklearn.pipeline import Pipeline  # noqa: PLC0415

    model = RandomForestRegressor(
        n_estimators=n_estimators,
        min_samples_leaf=min_samples_leaf,
        max_features=max_features,
        random_state=seed,
        n_jobs=n_jobs,
    )
    return Pipeline([("prepare", _coded()), ("model", model)])


def xgb(
    *,
    n_estimators: int,
    max_depth: int,
    min_child_weight: int,
    seed: int = SEED,
    n_jobs: int = -1,
) -> Pipeline:
    from sklearn.pipeline import Pipeline  # noqa: PLC0415
    from xgboost import XGBRegressor  # noqa: PLC0415

    model = XGBRegressor(
        n_estimators=n_estimators,
        max_depth=max_depth,
        min_child_weight=min_child_weight,
        learning_rate=BOOST_RATE,
        colsample_bytree=BOOST_COLUMNS,
        subsample=1.0,
        tree_method="hist",
        random_state=seed,
        n_jobs=n_jobs,
    )
    return Pipeline([("prepare", _coded()), ("model", model)])


def lgbm(
    *,
    n_estimators: int,
    num_leaves: int,
    min_data_in_leaf: int,
    seed: int = SEED,
    n_jobs: int = -1,
) -> Pipeline:
    from lightgbm import LGBMRegressor  # noqa: PLC0415
    from sklearn.pipeline import Pipeline  # noqa: PLC0415

    model = LGBMRegressor(
        n_estimators=n_estimators,
        num_leaves=num_leaves,
        min_child_samples=min_data_in_leaf,
        learning_rate=BOOST_RATE,
        colsample_bytree=BOOST_COLUMNS,
        subsample=1.0,
        subsample_freq=0,
        max_depth=-1,
        deterministic=True,
        force_row_wise=True,
        random_state=seed,
        n_jobs=n_jobs,
        verbose=-1,
    )
    return Pipeline([("prepare", _coded()), ("model", model)])


def forecaster(make: Callable[[], Pipeline]) -> Forecaster:
    """A CV forecaster: a fresh pipeline from `make`, fitted on `train`, forecasting `valid`."""

    def fit_and_forecast(train: pd.DataFrame, valid: pd.DataFrame) -> pd.Series:
        model = make().fit(train[list(FEATURES)], train["label"].astype(float))
        return pd.Series(model.predict(valid[list(FEATURES)]), index=valid.index, dtype=float)

    return fit_and_forecast

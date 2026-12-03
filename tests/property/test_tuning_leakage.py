"""Nested tuning never sees the year it forecasts, as a property (#24, T18; D-072, D-065).

Changing any label from the outer fold's gap day on (31 December 2018 and all of 2019, to any
value or to blank), or any input on the gap day, never changes any inner score, the setting
chosen for 2019 or any forecast for 2019. A 2019 row's own inputs, such as its D-1 mean, rightly
move its own forecast, so they stay. A real Ridge pipeline is tuned over three alphas on a
small weekly table.

The unchanged table's run is the reference, computed on first use, not at import: every test
worker imports this file while collecting, and the run cost each of them about 1.4 s (#178).
"""

from functools import cache

import numpy as np
import pandas as pd
from hypothesis import given, settings
from hypothesis import strategies as st

from airwatch.features.build import FEATURE_COLUMNS
from airwatch.training.baselines import persistence
from airwatch.training.cv import cross_validate
from airwatch.training.models import forecaster, ridge
from airwatch.training.tuning import Setting, Tuned

GRID = ({"alpha": 1000.0}, {"alpha": 1.0}, {"alpha": 0.001})
NUMERIC = [c for c in FEATURE_COLUMNS if c not in ("monitor", "day_of_week")]


def base_table() -> pd.DataFrame:
    rng = np.random.default_rng(72)
    days = pd.DatetimeIndex(
        pd.date_range("2012-01-04", "2019-12-31", freq="7D").append(
            pd.DatetimeIndex(["2018-12-31"])
        )
    )
    n = len(days)
    out = pd.DataFrame({c: rng.normal(10, 3, n) for c in NUMERIC})
    out["day_of_week"] = days.day_of_week
    out["monitor"] = pd.Categorical(["040130019"] * n)
    out["target_day"] = days
    out["label"] = 2.0 * out["temp_mean"] + rng.normal(0, 2, n)
    out["pm_mean_d1"] = rng.normal(10, 3, n)
    return out.reset_index(drop=True)


BASE = base_table()
LATE = BASE.index[BASE["target_day"] >= "2018-12-31"].to_numpy()
GAP = int(BASE.index[BASE["target_day"] == "2018-12-31"][0])
value = st.floats(min_value=0, max_value=500, allow_nan=False)
maybe_value = st.one_of(st.just(float("nan")), value)


def run(table: pd.DataFrame) -> tuple[pd.DataFrame, dict[int, Setting], pd.Series]:
    seen: list[pd.Series] = []
    tuned = Tuned(GRID, lambda s: forecaster(lambda: ridge(alpha=s["alpha"])))

    def spy(train: pd.DataFrame, valid: pd.DataFrame) -> pd.Series:
        out = tuned(train, valid)
        seen.append(out)
        return out

    cross_validate(table, {"persistence": persistence, "tuned": spy})
    return tuned.inner, tuned.chosen, pd.concat(seen)


@cache
def reference() -> tuple[pd.DataFrame, dict[int, Setting], pd.Series]:
    return run(BASE)


@settings(deadline=None, max_examples=25)
@given(
    labels=st.lists(st.tuples(st.sampled_from(list(LATE)), maybe_value), max_size=30),
    gap=st.lists(st.tuples(st.sampled_from(NUMERIC), maybe_value), max_size=10),
)
def test_the_outer_years_labels_never_change_its_choice_or_forecasts(
    labels: list[tuple[int, float]], gap: list[tuple[str, float]]
) -> None:
    table = BASE.copy()
    for row, label in labels:
        table.loc[row, "label"] = label
    for column, v in gap:
        table.loc[GAP, column] = v
    inner, chosen, forecasts = run(table)
    base_inner, base_chosen, base_forecasts = reference()
    pd.testing.assert_frame_equal(inner, base_inner)
    assert chosen == base_chosen
    common = forecasts.index.intersection(base_forecasts.index)
    np.testing.assert_allclose(forecasts.loc[common], base_forecasts.loc[common])

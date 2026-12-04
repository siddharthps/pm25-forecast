"""The LSTM and the TCN never see a later day or the year they forecast, as a property (#26,
#27; D-075, D-076).

Both read its windows from a table of every day's inputs, 2019's included, so this is
where a leak would come from. Changing any input dated after a 2019 day D, and any label from
the gap day on, never changes any inner score, the setting chosen for 2019, or any forecast for
a day up to D. Earlier inputs, the gap day's included, rightly move the forecasts whose windows
hold them (D-075), so they stay. A tiny model of each kind is tuned over two settings on one
monitor's daily table, through the same `Tuned` as the other models.
"""

from functools import cache

import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from airwatch.training.sequence import SequenceForecaster, inputs_from
from airwatch.training.tuning import Setting, Tuned
from tests.unit.training.test_sequence import KINDS, NUMERIC, daily, small, split

pytestmark = pytest.mark.lstm

GRID = ({"window": 2}, {"window": 4})
BASE = daily("2014-01-01", "2019-12-31", monitors=("040130019",), seed=7).astype(
    dict.fromkeys(NUMERIC, float)
)
DAYS_2019 = BASE.index[BASE["target_day"].dt.year == 2019].to_numpy()
FROM_GAP = BASE.index[BASE["target_day"] >= "2018-12-31"].to_numpy()
value = st.floats(min_value=0, max_value=500, allow_nan=False)
maybe_value = st.one_of(st.just(float("nan")), value)


def run(table: pd.DataFrame, kind: str) -> tuple[pd.DataFrame, dict[int, Setting], pd.Series]:
    inputs = inputs_from(table)

    def make(s: Setting) -> SequenceForecaster:
        return small(inputs, kind, window=int(s["window"]))

    tuned = Tuned(GRID, make)
    train, valid = split(table)
    out = tuned(train[train["label"].notna()], valid)
    return tuned.inner, tuned.chosen, out


@cache
def reference(kind: str) -> tuple[pd.DataFrame, dict[int, Setting], pd.Series]:
    return run(BASE, kind)


@pytest.mark.parametrize("kind", KINDS)
@settings(deadline=None, max_examples=8)
@given(
    cut=st.sampled_from(list(DAYS_2019[:-1])),
    later=st.lists(
        st.tuples(st.integers(1, 364), st.sampled_from(NUMERIC), maybe_value), max_size=12
    ),
    labels=st.lists(st.tuples(st.sampled_from(list(FROM_GAP)), maybe_value), max_size=12),
)
def test_later_inputs_and_the_outer_years_labels_never_move_a_forecast(
    kind: str, cut: int, later: list[tuple[int, str, float]], labels: list[tuple[int, float]]
) -> None:
    table = BASE.copy()
    last = int(DAYS_2019[-1])
    for ahead, column, v in later:
        table.loc[min(cut + ahead, last), column] = v
    for row, label in labels:
        table.loc[row, "label"] = label
    inner, chosen, forecasts = run(table, kind)
    base_inner, base_chosen, base_forecasts = reference(kind)
    pd.testing.assert_frame_equal(inner, base_inner)
    assert chosen == base_chosen
    upto = base_forecasts.index[base_forecasts.index <= cut]
    np.testing.assert_array_equal(
        forecasts.loc[upto].to_numpy(), base_forecasts.loc[upto].to_numpy()
    )

"""No row dated after the target day reaches the model's forecast (#212, D-084, D-075).

Kept rows for any later days, with any values, whether in the bucket or mixed into the rows
handed in, leave every forecast and its padding exactly as they were.
"""

from datetime import timedelta

import pandas as pd
from hypothesis import given, settings
from hypothesis import strategies as st

from airwatch.features.daily import encode_rows, rows_key
from airwatch.forecast.model import model_forecasts, window_rows
from tests.unit.forecast.fakes import SITES, TARGET, FakeServed, MemoryStore, feature_rows

any_value = st.floats(min_value=-20, max_value=5000, allow_nan=False)


def store_before_target() -> MemoryStore:
    store = MemoryStore()
    for back in (1, 2):
        day = TARGET - timedelta(days=back)
        store.put(rows_key(day), encode_rows(feature_rows([day])))
    return store


@settings(deadline=None, max_examples=40)
@given(any_value, st.integers(1, 5), st.integers(1, 4), st.booleans())
def test_later_days_change_no_forecast(value: float, later: int, window: int, mixed: bool) -> None:
    today = feature_rows([TARGET], pm=12.0)
    base_rows = window_rows(store_before_target(), TARGET, today, window=window)
    base = model_forecasts(FakeServed(window=window), base_rows, TARGET, SITES)

    store = store_before_target()
    extra = [TARGET + timedelta(days=n) for n in range(1, later + 1)]
    for day in extra:
        store.put(rows_key(day), encode_rows(feature_rows([day], pm=value)))
    rows = window_rows(store, TARGET, today, window=window)
    if mixed:
        rows = pd.concat([rows, feature_rows(extra, pm=value)], ignore_index=True)
    assert model_forecasts(FakeServed(window=window), rows, TARGET, SITES) == base

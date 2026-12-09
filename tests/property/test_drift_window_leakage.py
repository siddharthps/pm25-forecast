"""The weekly drift verdict never sees a kept row dated after its run day (#234, D-088).

Any kept days after the run day, with any values, leave the week's window and summary exactly as
they were. The fake report's distances are computed from the window it is given, so a leaked
row would change them.
"""

from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from functools import cache

import pandas as pd
from hypothesis import given, settings
from hypothesis import strategies as st

from airwatch.features.daily import keep_rows
from airwatch.monitoring import drift, weekly
from tests.unit.forecast.fakes import MemoryStore, feature_rows

RUN_DAY = date(2026, 12, 14)
SITES = ("040130019", "040134003")
THRESHOLDS = dict.fromkeys(drift.DRIFT_COLUMNS, 1e9)


def _from_window(
    _reference: pd.DataFrame, current: pd.DataFrame, _thresholds: Mapping[str, float]
) -> weekly.Built:
    distances = {c: float(current[c].abs().mean()) for c in drift.DRIFT_NUMERIC}
    distances["monitor"] = float(len(current))
    return weekly.Built(distances=distances, drift_count=0, html=b"<html></html>")


def _summary(private: MemoryStore) -> dict[str, object]:
    out = weekly.run(
        private,
        MemoryStore(),
        run_day=RUN_DAY,
        reference=drift.complete_rows(feature_rows([date(2024, 12, 1)], SITES)),
        thresholds=THRESHOLDS,
        build=_from_window,
        written_at=datetime(2026, 12, 14, 13, tzinfo=UTC),
        write=False,
    )
    return out.summary


@cache
def _base_objects() -> tuple[tuple[str, bytes], ...]:
    store = MemoryStore()
    for back in range(drift.WINDOW_DAYS):
        day = RUN_DAY - timedelta(days=back)
        keep_rows(store, day, feature_rows([day], SITES, pm=5.0))
    return tuple(store.objects.items())


def _base() -> MemoryStore:
    store = MemoryStore()
    store.objects = dict(_base_objects())
    return store


@cache
def _base_summary() -> str:
    return repr(_summary(_base()))


@settings(deadline=None, max_examples=40)
@given(
    st.sets(st.integers(min_value=1, max_value=10), min_size=1, max_size=4),
    st.floats(min_value=-50, max_value=5000, allow_nan=False),
)
def test_kept_rows_after_the_run_day_change_nothing(later: set[int], pm: float) -> None:
    seen = _base()
    for ahead in later:
        day = RUN_DAY + timedelta(days=ahead)
        keep_rows(seen, day, feature_rows([day], SITES, pm=pm))
    assert repr(_summary(seen)) == _base_summary()


def test_the_property_can_fail() -> None:
    """Guards the guard: a row on the run day itself does change the verdict."""
    seen = MemoryStore()
    for back in range(drift.WINDOW_DAYS):
        day = RUN_DAY - timedelta(days=back)
        keep_rows(seen, day, feature_rows([day], SITES, pm=5.0 if back else 900.0))
    assert repr(_summary(seen)) != _base_summary()

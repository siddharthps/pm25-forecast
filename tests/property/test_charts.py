"""Charts 2 to 4's "must never" rules (#79; D-092), on generated data.

A month's entry in chart 2 depends on that month's rows alone: dropping every other month's rows
never changes it. Chart 3 is the same whatever order the scores come in.
"""

from datetime import date, timedelta
from random import Random

import pandas as pd
from hypothesis import given
from hypothesis import strategies as st

from airwatch.evaluation import charts
from airwatch.evaluation.guard import TestRead

PM = st.floats(0.0, 200.0, allow_nan=False)
ROWS = st.lists(st.tuples(st.integers(0, 364), PM, PM, PM), min_size=1, max_size=40)


def _frame(rows: list[tuple[int, float, float, float]]) -> pd.DataFrame:
    return pd.DataFrame(
        [(date(2025, 1, 1) + timedelta(days=d), y, m, p) for d, y, m, p in rows],
        columns=["target_day", "label", "tcn", "persistence"],
    )


@given(ROWS, st.integers(1, 12))
def test_a_months_entry_depends_on_its_own_rows_alone(
    rows: list[tuple[int, float, float, float]], month: int
) -> None:
    table = _frame(rows)
    whole = charts.months(table, "tcn", key=TestRead())["months"][month - 1]
    own = table[pd.to_datetime(table["target_day"]).dt.month == month]
    if own.empty:
        assert whole == {"month": month, "rows": 0, "mae": {"tcn": None, "persistence": None}}
    else:
        assert charts.months(own, "tcn", key=TestRead())["months"][month - 1] == whole


@given(st.lists(st.tuples(PM, PM), max_size=5), st.integers(1, 10), st.randoms())
def test_live_ignores_the_order_of_the_scores(
    pairs: list[tuple[float, float]], n_days: int, rng: Random
) -> None:
    scores = [
        {
            "forecast_date": (date(2026, 12, 11) + timedelta(days=k)).isoformat(),
            "method": "tcn",
            "monitors": [{"forecast_ug_m3": f, "actual_ug_m3": a} for f, a in pairs],
            "city": {"mae_ug_m3": None},
        }
        for k in range(n_days)
    ]
    shuffled = rng.sample(scores, len(scores))
    as_of = date(2026, 12, 31)
    assert charts.live(shuffled, as_of=as_of) == charts.live(scores, as_of=as_of)

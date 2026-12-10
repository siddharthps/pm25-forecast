"""Leakage and per-monitor rules for the CV harness and the baselines, as properties (#22, T16).

- Changing any row from a fold's gap day on (its label or its D-1 mean, to any value or to
  blank) never changes a forecast that fold makes from its training rows (D-008, D-065).
- Changing another monitor's labels, or shuffling the rows, never changes a monitor's
  climatology.
"""

from datetime import date, timedelta

import numpy as np
import pandas as pd
from hypothesis import given, settings
from hypothesis import strategies as st

from airwatch.training.baselines import climatology, persistence
from airwatch.training.cv import cross_validate
from airwatch.training.split import folds

A, B = "040130019", "040131003"
FIRST = date(2017, 1, 1)
LAST = date(2020, 12, 31)
SPAN = (LAST - FIRST).days

value = st.floats(min_value=0, max_value=500, allow_nan=False)
maybe_value = st.one_of(st.just(float("nan")), value)
rows = st.lists(
    st.tuples(st.sampled_from([A, B]), st.integers(0, SPAN), value, value),
    min_size=1,
    max_size=40,
)


def table(drawn: list[tuple[str, int, float, float]]) -> pd.DataFrame:
    return pd.DataFrame(
        [(s, FIRST + timedelta(days=k), y, d1) for s, k, y, d1 in drawn],
        columns=["site_id", "target_day", "label", "pm_mean_d1"],
    )


def forecasts(t: pd.DataFrame) -> dict[tuple[int, int], float]:
    """Climatology's forecast for every row each fold asks about, keyed by (fold, row)."""
    seen: dict[tuple[int, int], float] = {}
    fold_of = {f.valid_first: f.year for f in folds()}

    def spy(train: pd.DataFrame, valid: pd.DataFrame) -> pd.Series:
        out = climatology(train, valid)
        year = fold_of[date(pd.Timestamp(valid["target_day"].min()).year, 1, 1)]
        seen.update({(year, int(i)): float(v) for i, v in zip(out.index, out, strict=True)})
        return out.fillna(0.0)

    cross_validate(t, {"persistence": persistence, "climatology": spy})
    return seen


@settings(deadline=None)
@given(base=rows, late=st.lists(st.tuples(st.integers(0, 39), maybe_value, maybe_value)))
def test_rows_after_the_training_days_never_change_a_folds_forecasts(
    base: list[tuple[str, int, float, float]], late: list[tuple[int, float, float]]
) -> None:
    t = table(base)
    before = forecasts(t)
    for fold in [f for f in folds() if f.valid_first <= LAST]:
        changed = t.copy()
        after = changed["target_day"] > fold.train_last
        for i, y, d1 in late:
            if i < len(changed) and after.iloc[i]:
                changed.loc[changed.index[i], ["label", "pm_mean_d1"]] = [y, d1]
        fold_before = {k: v for k, v in before.items() if k[0] == fold.year}
        fold_after = {
            k: v for k, v in forecasts(changed).items() if k[0] == fold.year and k in fold_before
        }
        np.testing.assert_array_equal(
            [fold_before[k] for k in sorted(fold_after)],
            [fold_after[k] for k in sorted(fold_after)],
        )


@given(base=rows, other=st.lists(value, min_size=40, max_size=40), seed=st.integers(0, 2**16))
def test_another_monitor_or_the_row_order_never_changes_a_monitors_climatology(
    base: list[tuple[str, int, float, float]], other: list[float], seed: int
) -> None:
    t = table(base)
    query = pd.DataFrame(
        {"site_id": [A] * 12, "target_day": [date(2021, m, 15) for m in range(1, 13)]}
    )
    before = climatology(t, query)
    changed = t.copy()
    is_b = changed["site_id"] == B
    changed.loc[is_b, "label"] = other[: int(is_b.sum())]
    shuffled = changed.sample(frac=1.0, random_state=seed)
    np.testing.assert_array_equal(before.to_numpy(), climatology(shuffled, query).to_numpy())


def test_the_fold_leakage_property_cannot_fail_on_time() -> None:
    """It runs with no per-example deadline (#262, D-093, as D-060).

    Each example runs the whole CV three times; under 12 workers with coverage one took 257.72 ms
    against the default 200 ms and failed as FlakyFailure. Speed is the suite budget's job.
    """
    prop = test_rows_after_the_training_days_never_change_a_folds_forecasts
    assert prop._hypothesis_internal_use_settings.deadline is None  # type: ignore[attr-defined]

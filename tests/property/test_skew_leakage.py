"""Leakage in T22's skew folds, as a property (#28; D-077, D-008).

Changing any row from a fold's gap day on, in either table (its label, its D-1 mean or its
weather, to any value or to blank), never changes what that fold trains on, so never changes a
forecast that fold's models make.
"""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
from hypothesis import given
from hypothesis import strategies as st

from airwatch.features.build import FEATURE_COLUMNS
from airwatch.training import skew

A, B = "040130019", "040131003"
FIRST = date(2024, 5, 1)
LAST = date(2024, 12, 31)
SPAN = (LAST - FIRST).days

value = st.floats(min_value=0, max_value=500, allow_nan=False)
maybe_value = st.one_of(st.just(float("nan")), value)
changes = st.lists(
    st.tuples(
        st.integers(0, 2 * (SPAN + 1) - 1),
        st.sampled_from(["label", "pm_mean_d1", "temp_mean"]),
        maybe_value,
        st.booleans(),
    ),
    max_size=30,
)


def tables() -> tuple[pd.DataFrame, pd.DataFrame]:
    rows = []
    for k in range(SPAN + 1):
        for i, site in enumerate((A, B)):
            label = 3.0 + (k * 7 + i * 3) % 11
            row: dict[str, object] = dict.fromkeys(FEATURE_COLUMNS, 0.0)
            row |= {"site_id": site, "target_day": FIRST + timedelta(days=k), "label": label}
            row |= {"pm_mean_d1": label + 1, "monitor": site, "temp_mean": 20.0 + k % 5}
            rows.append(row)
    era5 = pd.DataFrame(rows)
    gfs = era5.copy()
    gfs["temp_mean"] = gfs["temp_mean"] + 2.0
    return era5, gfs


class Training:
    """A stand-in model that remembers, per fit, a fingerprint of its training rows."""

    def __init__(self) -> None:
        self.seen: list[tuple[float, float, int]] = []

    def __call__(self, train: pd.DataFrame) -> skew.Predict:
        self.seen.append(
            (
                float(train["label"].sum()),
                float(np.nansum(train["temp_mean"]) + np.nansum(train["pm_mean_d1"])),
                len(train),
            )
        )
        level = float(train["label"].mean())
        return lambda valid: pd.Series(level, index=valid.index)


def fingerprints(
    era5: pd.DataFrame, gfs: pd.DataFrame, folds: list[skew.MonthFold] | None = None
) -> list[tuple[float, float, int]]:
    spy = Training()
    skew.measure(era5, gfs, fit=spy, folds=folds)
    return spy.seen


ERA5, GFS = tables()
BEFORE = fingerprints(ERA5, GFS)
DAYS: list[date] = list(ERA5["target_day"])


@given(st.integers(0, len(skew.month_folds()) - 1), changes)
def test_rows_from_a_folds_gap_day_on_never_change_what_it_trains_on(
    fold_no: int, drawn: list[tuple[int, str, float, bool]]
) -> None:
    fold = skew.month_folds()[fold_no]
    e, g = ERA5.copy(), GFS.copy()
    for i, column, new, weather_in_era5 in drawn:
        if DAYS[i] <= fold.train_last:
            continue
        if column == "temp_mean":
            (e if weather_in_era5 else g).loc[i, column] = new
        else:
            e.loc[i, column] = new
            g.loc[i, column] = new
    after = fingerprints(e, g, [fold])
    np.testing.assert_array_equal(after[0], BEFORE[2 * fold_no])
    np.testing.assert_array_equal(after[1], BEFORE[2 * fold_no + 1])


def test_the_fingerprint_does_see_a_change_inside_a_folds_training_days() -> None:
    """The property can fail: a label changed before July's cut-off changes July's fits."""
    e, g = ERA5.copy(), GFS.copy()
    i = int(e.index[e["target_day"] == date(2024, 6, 1)][0])
    e.loc[i, "label"] = g.loc[i, "label"] = 400.0
    after = fingerprints(e, g)
    assert after[0] != BEFORE[0]
    assert after[1] != BEFORE[1]

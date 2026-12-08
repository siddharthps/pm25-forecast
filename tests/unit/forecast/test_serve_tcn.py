"""Train/serve: the daily path's TCN forecast equals the training code's (#212, D-084).

A small TCN is fitted by the training code. The daily path keeps each window day's rows as
Parquet (D-083), reads them back with this morning's rows, and forecasts from the promoted file.
Both must give the same numbers, exactly, including for a window holding blank features (the
backfill left some on monitor 040210001), whose forecast must still be finite.
"""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from airwatch.features.daily import keep_rows
from airwatch.forecast.model import model_forecasts, window_rows
from airwatch.timeutil import issue_time_utc
from airwatch.training.sequence import inputs_from, load_model_file, model_file
from tests.unit.forecast.fakes import MemoryStore
from tests.unit.training.test_sequence import MONITORS, daily, small, split

pytestmark = pytest.mark.lstm

TARGET = date(2019, 3, 31)
WINDOW = 3
BLANKED = ("pm_mean_d1", "temp_mean", "rh_mean")


def as_kept(table: pd.DataFrame, day: date) -> pd.DataFrame:
    """The table's rows for `day` as the daily run keeps them: keys first, no label."""
    rows = table[table["target_day"].dt.date == day].drop(columns="label")
    kept: pd.DataFrame = rows.assign(
        site_id=rows["monitor"].astype(str).astype("string"),
        target_day=day,
        issue_at_utc=pd.Timestamp(issue_time_utc(day)),
        backfilled=False,
    ).reset_index(drop=True)
    return kept


def both_paths(table: pd.DataFrame) -> tuple[np.ndarray, list[float]]:
    train, _ = split(table)
    model = small(inputs_from(table), "tcn", window=WINDOW)
    fit = model.fit(train)
    target_rows = table[table["target_day"].dt.date == TARGET]
    trained = model.forecast(fit, target_rows)

    store = MemoryStore()
    for back in range(1, WINDOW):
        day = TARGET - timedelta(days=back)
        keep_rows(store, day, as_kept(table, day))
    rows = window_rows(store, TARGET, as_kept(table, TARGET), window=WINDOW)
    served = load_model_file(model_file(model, fit))
    forecasts, missing = model_forecasts(served, rows, TARGET, MONITORS)
    assert missing == []
    assert [f["padded_days"] for f in forecasts] == [0] * len(MONITORS)
    return trained, [f["forecast_ug_m3"] for f in forecasts]


def test_the_daily_path_forecasts_exactly_what_the_training_code_does() -> None:
    trained, served = both_paths(daily("2017-01-01", "2019-03-31"))
    np.testing.assert_array_equal(served, trained)


def test_a_window_holding_blanks_forecasts_the_same_finite_numbers() -> None:
    table = daily("2017-01-01", "2019-03-31")
    blank = (table["monitor"] == MONITORS[0]) & (
        table["target_day"].dt.date == TARGET - timedelta(days=1)
    )
    table.loc[blank, list(BLANKED)] = np.nan
    trained, served = both_paths(table)
    assert np.isfinite(served).all()
    np.testing.assert_array_equal(served, trained)

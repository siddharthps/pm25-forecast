"""The three baselines (#22, T16; D-009, D-065), as forecasters: `(train, valid) -> forecasts`.

- **Persistence:** tomorrow is D-1's mean, the last complete day at the issue time.
- **Climatology:** each monitor's mean of its training labels within ±15 days of the target
  date, wrapping across the new year. Dates sit on a 366-day calendar where 29 February has its
  own place, so the window is one day narrower across the end of February in other years.
  Every value counts once. Built only from the rows it is given, so in CV only from the fold's
  training rows.
- **CAMS:** its daily mean for the target day (`weather.cams.daily_means`), as loaded.

A forecaster returns a Series on `valid`'s index; NaN where it has no forecast. `MAIN` is the
baselines on every CV row; `WITH_CAMS` adds CAMS for its own table (D-065), and its length is
the write-up's baseline count (#79).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

import numpy as np
import pandas as pd

__all__ = [
    "CALENDAR_PLACES",
    "MAIN",
    "WINDOW_DAYS",
    "WITH_CAMS",
    "calendar_place",
    "cams",
    "climatology",
    "persistence",
]

WINDOW_DAYS = 15
CALENDAR_PLACES = 366
FEBRUARY = 2


def calendar_place(days: pd.Series) -> np.ndarray:
    """Each day's place on a 366-day calendar: 1 January is 0, 29 February 59, 31 December 365."""
    as_dates = pd.DatetimeIndex(pd.to_datetime(days))
    after_february = (as_dates.month > FEBRUARY) & ~as_dates.is_leap_year
    return np.asarray(as_dates.day_of_year - 1 + after_february, dtype=int)


def persistence(_train: pd.DataFrame, valid: pd.DataFrame) -> pd.Series:
    return valid["pm_mean_d1"].astype(float)


def cams(_train: pd.DataFrame, valid: pd.DataFrame) -> pd.Series:
    return valid["cams_mean"].astype(float)


def _window_means(train: pd.DataFrame) -> dict[str, np.ndarray]:
    means = {}
    offsets = np.arange(-WINDOW_DAYS, WINDOW_DAYS + 1)
    for site, rows in train.groupby("site_id", sort=True):
        places = calendar_place(rows["target_day"])
        total = np.bincount(
            places, weights=rows["label"].to_numpy(float), minlength=CALENDAR_PLACES
        )
        count = np.bincount(places, minlength=CALENDAR_PLACES).astype(float)
        sums = sum(np.roll(total, k) for k in offsets)
        counts = sum(np.roll(count, k) for k in offsets)
        with np.errstate(invalid="ignore", divide="ignore"):
            means[str(site)] = np.where(counts > 0, sums / counts, np.nan)
    return means


def climatology(train: pd.DataFrame, valid: pd.DataFrame) -> pd.Series:
    labelled = train[train["label"].notna()]
    means = _window_means(labelled)
    places = calendar_place(valid["target_day"])
    blank = np.full(CALENDAR_PLACES, np.nan)
    values = [
        means.get(str(site), blank)[place]
        for site, place in zip(valid["site_id"], places, strict=True)
    ]
    return pd.Series(values, index=valid.index, dtype=float)


Baseline = Callable[[pd.DataFrame, pd.DataFrame], pd.Series]
MAIN: Mapping[str, Baseline] = {"persistence": persistence, "climatology": climatology}
WITH_CAMS: Mapping[str, Baseline] = {**MAIN, "cams": cams}

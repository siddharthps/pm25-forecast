"""The three baselines (#22, T16; D-009, D-065).

Persistence is D-1's mean. Climatology is each monitor's mean of its training labels within
±15 days of the date on a 366-day calendar (29 February has its own place), wrapping across the
new year. CAMS is its daily mean for the target day, as loaded.
"""

from datetime import date

import numpy as np
import pandas as pd
import pytest

from airwatch.training.baselines import (
    WINDOW_DAYS,
    calendar_place,
    cams,
    climatology,
    persistence,
)

A, B = "040130019", "040131003"


def train(rows: list[tuple[str, date, float]]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=["site_id", "target_day", "label"])


def valid(rows: list[tuple[str, date]]) -> pd.DataFrame:
    return pd.DataFrame(
        rows, columns=["site_id", "target_day"], index=[10 + i for i in range(len(rows))]
    )


def test_the_window_is_15_days_each_side() -> None:
    assert WINDOW_DAYS == 15


def test_climatology_is_the_mean_of_the_monitors_labels_near_the_date() -> None:
    """Jan 10 (10) and Jan 20 (20) are within 15 days of Jan 15; Mar 1 (99) is not: 15."""
    t = train(
        [(A, date(2018, 1, 10), 10.0), (A, date(2018, 1, 20), 20.0), (A, date(2018, 3, 1), 99.0)]
    )
    out = climatology(t, valid([(A, date(2019, 1, 15))]))
    assert out.tolist() == [15.0]
    assert out.index.tolist() == [10]


def test_every_value_counts_once_so_busier_dates_weigh_more() -> None:
    """Three values on Jan 14 and one on Jan 16: (3 x 4 + 8) / 4 = 5."""
    t = train(
        [(A, date(y, 1, 14), 4.0) for y in (2015, 2016, 2017)] + [(A, date(2018, 1, 16), 8.0)]
    )
    assert climatology(t, valid([(A, date(2019, 1, 15))])).tolist() == [5.0]


@pytest.mark.parametrize(("day", "kept"), [(date(2018, 1, 30), True), (date(2018, 1, 31), False)])
def test_the_window_edge(day: date, kept: bool) -> None:
    t = train([(A, date(2018, 1, 15), 10.0), (A, day, 30.0)])
    assert climatology(t, valid([(A, date(2019, 1, 15))])).tolist() == [20.0 if kept else 10.0]


@pytest.mark.parametrize(("day", "kept"), [(date(2017, 12, 31), True), (date(2017, 12, 30), False)])
def test_the_window_edge_before_the_date(day: date, kept: bool) -> None:
    """Killed mutmut survivor (#22): the window reaches 15 days back as well as forward."""
    t = train([(A, date(2018, 1, 15), 10.0), (A, day, 30.0)])
    assert climatology(t, valid([(A, date(2019, 1, 15))])).tolist() == [20.0 if kept else 10.0]


def test_the_window_wraps_across_the_new_year() -> None:
    """Dec 25 is 11 days before Jan 5."""
    t = train([(A, date(2018, 12, 25), 30.0), (A, date(2018, 6, 1), 1.0)])
    assert climatology(t, valid([(A, date(2019, 1, 5))])).tolist() == [30.0]
    assert climatology(t, valid([(A, date(2019, 12, 20))])).tolist() == [30.0]


def test_29_february_has_its_own_place() -> None:
    """29 Feb is one place before 1 Mar, and 16 places before 16 Mar, outside the window."""
    t = train([(A, date(2016, 2, 29), 7.0), (A, date(2018, 3, 16), 9.0)])
    out = climatology(t, valid([(A, date(2019, 3, 1)), (A, date(2019, 3, 16))]))
    assert out.tolist() == [8.0, 9.0]


def test_another_monitors_labels_never_count() -> None:
    t = train([(A, date(2018, 1, 15), 10.0), (B, date(2018, 1, 15), 1000.0)])
    out = climatology(t, valid([(A, date(2019, 1, 15)), (B, date(2019, 1, 15))]))
    assert out.tolist() == [10.0, 1000.0]


def test_no_training_label_near_the_date_gives_a_blank() -> None:
    t = train([(A, date(2018, 6, 1), 10.0)])
    out = climatology(t, valid([(A, date(2019, 1, 15)), (B, date(2019, 6, 1))]))
    assert np.isnan(out).all()


def test_timestamps_work_as_days() -> None:
    t = train([(A, date(2018, 1, 15), 10.0)])
    t["target_day"] = pd.to_datetime(t["target_day"])
    v = valid([(A, date(2019, 1, 15))])
    v["target_day"] = pd.to_datetime(v["target_day"])
    assert climatology(t, v).tolist() == [10.0]


def test_persistence_is_d1s_mean() -> None:
    v = valid([(A, date(2019, 1, 15)), (B, date(2019, 1, 15))]).assign(pm_mean_d1=[3.5, np.nan])
    out = persistence(train([]), v)
    assert out.index.tolist() == [10, 11]
    assert out.iloc[0] == 3.5
    assert np.isnan(out.iloc[1])


def test_cams_is_its_daily_mean_for_the_target_day() -> None:
    v = valid([(A, date(2023, 1, 15))]).assign(cams_mean=[12.25])
    assert cams(train([]), v).tolist() == [12.25]


@pytest.mark.parametrize("year", [2016, 2019])
def test_calendar_places_match_a_leap_year_reference(year: int) -> None:
    days = pd.Series(pd.date_range(f"{year}-01-01", f"{year}-12-31").date)
    reference = [date(2000, d.month, d.day).timetuple().tm_yday - 1 for d in days]
    assert calendar_place(days).tolist() == reference
    assert calendar_place(days).tolist()[-1] == 365

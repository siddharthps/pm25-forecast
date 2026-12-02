"""The label: each monitor's AQS mean over local target day D+1 (#22, T16; SPEC § Target, D-032).

Co-located instruments are averaged per hour first, and a day needs at least 18 such hours
(`aqs.daily_means`). The label lives in its own module, never among the features (D-062), and
an hour from the 2025 test year is refused (D-008).
"""

from datetime import date

import pandas as pd
import pytest

from airwatch.observations.schema import concat_hourly
from airwatch.training.labels import LABEL_COLUMNS, labels
from airwatch.training.split import TestYearError
from tests.unit.features.helpers import PHOENIX, SITE_A, SITE_B, pm_day

DAY = date(2024, 3, 10)


def test_a_label_is_the_days_mean_and_names_its_target_day() -> None:
    hourly = concat_hourly([pm_day(DAY, list(range(24)))])
    out = labels(hourly, PHOENIX)
    assert list(out.columns) == list(LABEL_COLUMNS)
    assert out.to_dict("records") == [
        {"site_id": SITE_A, "target_day": DAY, "label": 11.5, "n_hours": 24}
    ]


def test_co_located_instruments_are_averaged_per_hour_first() -> None:
    hourly = concat_hourly([pm_day(DAY, 10.0, poc=1), pm_day(DAY, 20.0, poc=2, hours=18)])
    out = labels(hourly, PHOENIX)
    assert out["label"].item() == pytest.approx((18 * 15.0 + 6 * 10.0) / 24)
    assert out["n_hours"].item() == 24


@pytest.mark.parametrize(("hours", "kept"), [(18, True), (17, False)])
def test_a_day_needs_18_hours(hours: int, kept: bool) -> None:
    hourly = concat_hourly([pm_day(DAY, 5.0, hours=hours), pm_day(DAY, 7.0, site=SITE_B)])
    out = labels(hourly, PHOENIX)
    assert (SITE_A in set(out["site_id"])) is kept
    assert SITE_B in set(out["site_id"])


def test_rows_are_sorted_by_monitor_then_day() -> None:
    later = date(2024, 3, 11)
    hourly = concat_hourly(
        [pm_day(later, 1.0, site=SITE_B), pm_day(DAY, 2.0, site=SITE_B), pm_day(later, 3.0)]
    )
    out = labels(hourly, PHOENIX)
    assert list(zip(out["site_id"], out["target_day"], strict=True)) == [
        (SITE_A, later),
        (SITE_B, DAY),
        (SITE_B, later),
    ]
    assert list(out.index) == [0, 1, 2]


def test_an_hour_from_2025_is_refused() -> None:
    hourly = concat_hourly([pm_day(date(2024, 12, 31), 5.0), pm_day(date(2025, 1, 1), 5.0)])
    with pytest.raises(TestYearError, match=r"^outside_dev_period:"):
        labels(hourly, PHOENIX)


def test_hours_before_the_period_give_no_label() -> None:
    hourly = concat_hourly([pm_day(date(2008, 12, 31), 5.0), pm_day(date(2009, 1, 1), 6.0)])
    out = labels(hourly, PHOENIX)
    assert list(out["target_day"]) == [date(2009, 1, 1)]


def test_no_hours_give_an_empty_table_with_the_columns() -> None:
    hourly = concat_hourly([pm_day(DAY, 5.0, hours=3)])
    out = labels(hourly, PHOENIX)
    assert out.empty
    assert list(out.columns) == list(LABEL_COLUMNS)
    assert isinstance(out, pd.DataFrame)

"""The label (#22, T16; SPEC § Target, D-032, D-062): a monitor's mean over local target day.

Built from AQS hourly data with the project's own daily rule (`aqs.daily_means`): co-located
instruments averaged per hour first, and at least 18 hours. It lives apart from the features, so
the leakage tests never see it as one. An hour from after the development period is refused
(D-008), unless T27's key is given (D-091): then hours through the test year count, and none
after it. A day before the period, which only part of its hours can reach, gets no label.
"""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

import pandas as pd

from airwatch.evaluation.guard import TestRead, require_key
from airwatch.observations.aqs import daily_means
from airwatch.observations.metadata import TEST_YEAR
from airwatch.training.split import DEV_FIRST, DEV_LAST, TestYearError, require_dev

if TYPE_CHECKING:
    from zoneinfo import ZoneInfo

__all__ = ["LABEL_COLUMNS", "labels"]

LABEL_COLUMNS = ("site_id", "target_day", "label", "n_hours")


def labels(hourly: pd.DataFrame, tz: ZoneInfo, *, key: TestRead | None = None) -> pd.DataFrame:
    """One row per (monitor, local day) with a valid daily mean, sorted by monitor and day."""
    local_days = hourly["time_utc"].dt.tz_convert(tz).dt.date
    kept = local_days[local_days >= DEV_FIRST]
    if key is None:
        require_dev(kept)
    else:
        require_key("labels", int((kept > DEV_LAST).sum()), key)
        late = int((kept > date(TEST_YEAR, 12, 31)).sum())
        if late:
            raise TestYearError(f"after_test_year: {late} hour(s) after {TEST_YEAR}-12-31")
    daily = daily_means(hourly, tz)
    daily = daily[daily["date_local"] >= DEV_FIRST]
    out = daily.rename(columns={"date_local": "target_day", "mean_ug_m3": "label"})
    out = out.sort_values(["site_id", "target_day"]).reset_index(drop=True)
    return pd.DataFrame(out, columns=list(LABEL_COLUMNS))

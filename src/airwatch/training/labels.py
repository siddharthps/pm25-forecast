"""The label (#22, T16; SPEC § Target, D-032, D-062): a monitor's mean over local target day.

Built from AQS hourly data with the project's own daily rule (`aqs.daily_means`): co-located
instruments averaged per hour first, and at least 18 hours. It lives apart from the features, so
the leakage tests never see it as one. An hour from after the development period is refused
(D-008); a day before it, which only part of its hours can reach, gets no label.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pandas as pd

from airwatch.observations.aqs import daily_means
from airwatch.training.split import DEV_FIRST, require_dev

if TYPE_CHECKING:
    from zoneinfo import ZoneInfo

__all__ = ["LABEL_COLUMNS", "labels"]

LABEL_COLUMNS = ("site_id", "target_day", "label", "n_hours")


def labels(hourly: pd.DataFrame, tz: ZoneInfo) -> pd.DataFrame:
    """One row per (monitor, local day) with a valid daily mean, sorted by monitor and day."""
    local_days = hourly["time_utc"].dt.tz_convert(tz).dt.date
    require_dev(local_days[local_days >= DEV_FIRST])
    daily = daily_means(hourly, tz)
    daily = daily[daily["date_local"] >= DEV_FIRST]
    out = daily.rename(columns={"date_local": "target_day", "mean_ug_m3": "label"})
    out = out.sort_values(["site_id", "target_day"]).reset_index(drop=True)
    return pd.DataFrame(out, columns=list(LABEL_COLUMNS))

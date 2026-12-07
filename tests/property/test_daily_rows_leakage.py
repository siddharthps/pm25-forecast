"""A kept day's rows never see what was published at or after its issue time (#211, D-083).

Any AirNow or live-GFS rows published at or after the issue time, with any values, leave the
day's rows exactly as they were: what the daily run keeps is what it knew.
"""

from datetime import timedelta

import pandas as pd
from hypothesis import given, settings
from hypothesis import strategies as st

from airwatch.features import daily
from tests.unit.features.helpers import ISSUE_AT, PHOENIX, SITES, TARGET, pm_day, weather_day
from tests.unit.features.test_daily import inputs

any_value = st.floats(min_value=-20, max_value=5000, allow_nan=False)
late = st.integers(min_value=0, max_value=72 * 60)


@settings(deadline=None, max_examples=40)
@given(any_value, any_value, late, st.sampled_from(SITES), st.integers(0, 6))
def test_rows_published_at_or_after_the_issue_time_change_nothing(
    pm_value: float, temp: float, minutes: int, site: str, days_back: int
) -> None:
    pm, weather = inputs()
    published = ISSUE_AT + timedelta(minutes=minutes)
    extra_pm = pm_day(
        TARGET - timedelta(days=2 + days_back),
        pm_value,
        site=site,
        source="airnow",
        available_at=published,
    )
    extra_wx = weather_day(
        TARGET,
        site=site,
        source="gfs_live",
        values={"temperature_2m": temp},
        run_start=published,
        available_at=published,
    )
    seen = daily.daily_rows(
        pd.concat([pm, extra_pm], ignore_index=True),
        pd.concat([weather.assign(source="gfs_live"), extra_wx], ignore_index=True),
        TARGET,
        sites=SITES,
        tz=PHOENIX,
        backfilled=False,
    )
    base = daily.daily_rows(
        pm, weather.assign(source="gfs_live"), TARGET, sites=SITES, tz=PHOENIX, backfilled=False
    )
    pd.testing.assert_frame_equal(seen, base)

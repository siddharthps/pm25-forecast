"""A year's inputs as the forecasts were issued (#33; D-007, D-051, D-106, D-112).

The test year is scored on what the live run would have had at each issue time (D-007): the
features on the archived GFS forecasts, built by the same code as T22's 2024 table
(`history.load_inputs` with `build_features`), so on 2024 the two are equal (D-112's proof,
part b). The table starts `LEAD_IN_DAYS` before the year, so the longest window of the LSTM's and
the TCN's grids has its days on 1 January.

Weather and CAMS are stored by UTC year, and the year's last local day runs into the next UTC
year, so their next year's parts are read too, cut at the end of 31 December local time: that
day gets the full forecast the live run would have had. The labels are each monitor's own valid
daily means (`labels`, D-106); AQS parts follow the local year, so only the year's own is read.

Every loader refuses a part or a day after 2024 without T27's key (D-091), before reading.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TYPE_CHECKING

import pandas as pd

from airwatch.features.build import build_features
from airwatch.features.history import check_table, load_inputs
from airwatch.training.run_cv import load_cams, load_labels
from airwatch.weather.openmeteo import Source

if TYPE_CHECKING:
    from zoneinfo import ZoneInfo

    from airwatch.evaluation.guard import TestRead
    from airwatch.storage import S3Store

__all__ = ["LEAD_IN_DAYS", "YearInputs", "feature_days", "issued_features", "year_inputs"]

LEAD_IN_DAYS = 28


@dataclass(frozen=True)
class YearInputs:
    """The year's feature table (with its lead-in), labels and CAMS daily means."""

    features: pd.DataFrame
    labels: pd.DataFrame
    cams: pd.DataFrame


def feature_days(year: int) -> list[date]:
    """Every target day of the year's feature table: the lead-in, then the year."""
    first = date(year, 1, 1) - timedelta(days=LEAD_IN_DAYS)
    n = (date(year, 12, 31) - first).days + 1
    return [first + timedelta(days=k) for k in range(n)]


def issued_features(  # noqa: PLR0913  (the store, the monitors, the zone, the days, which parts, the key)
    store: S3Store,
    sites: Sequence[str],
    tz: ZoneInfo,
    days: Sequence[date],
    *,
    years: range,
    key: TestRead | None = None,
) -> pd.DataFrame:
    """The feature table for `days` on the GFS archive, from the parts for `years`."""
    pm, wx = load_inputs(
        store,
        sites,
        tz,
        years=years,
        weather=Source.GFS_ARCHIVE,
        last_day=days[-1],
        key=key,
    )
    table = build_features(pm, wx, days, sites=sites, tz=tz)
    check_table(table, sites, days, period=(days[0], days[-1]))
    return table


def year_inputs(
    store: S3Store, sites: Sequence[str], tz: ZoneInfo, year: int, *, key: TestRead | None = None
) -> YearInputs:
    """`year`'s features (GFS, with the lead-in), labels and CAMS means."""
    last = date(year, 12, 31)
    features = issued_features(
        store, sites, tz, feature_days(year), years=range(year - 1, year + 2), key=key
    )
    labels = load_labels(store, tz, years=range(year, year + 1), last_day=last, key=key)
    labels = labels[pd.to_datetime(labels["target_day"]).dt.year == year].reset_index(drop=True)
    cams = load_cams(
        store, sites, tz, years=range(year, year + 2), days=(date(year, 1, 1), last), key=key
    )
    return YearInputs(features=features, labels=labels, cams=cams)

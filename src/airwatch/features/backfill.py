"""The 28 target days before the first daily-kept one, rebuilt and kept once (#211, D-083).

The window the sequence models read (D-075) needs days the daily job never built. This fills
them: each AirNow local day is fetched again once and counted by measurement time
(`daily.as_measured`, the stand-in), the GFS archive is fetched once a site for the whole span,
and each day goes through `daily.daily_rows` flagged `backfilled`. A day already kept is never
rewritten. A dry run (the default) writes nothing; `--apply` acts. A dry run still reads which
days are kept, so it counts what `--apply` would keep and what it would find already kept (#216).
"""

from __future__ import annotations

import argparse
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING

import pandas as pd

from airwatch.errors import ReportableError
from airwatch.features import daily
from airwatch.observations.schema import concat_hourly

if TYPE_CHECKING:
    from zoneinfo import ZoneInfo

    from airwatch.forecast.record import Store

__all__ = ["BACKFILL_DAYS", "BackfillError", "Outcome", "backfill", "first_daily_day", "summary"]

log = logging.getLogger(__name__)

BACKFILL_DAYS = 28

FetchArchive = Callable[[str, date, date], pd.DataFrame]


class BackfillError(ReportableError):
    """The backfill can't start: a rule name, then what's missing."""


@dataclass(frozen=True)
class Outcome:
    """A run's days and rows; `kept` is the days kept, or in a dry run the days `--apply`
    would keep, and `already` the days found kept before the run."""

    first_daily: date
    days: list[date]
    kept: int
    already: int
    rows: int


def _key_day(key: str) -> date:
    return date.fromisoformat(key.split("forecast_date=", 1)[1].split("/", 1)[0])


def first_daily_day(store: Store) -> date:
    """The earliest day the daily job kept itself (a backfilled day doesn't count)."""
    keys = sorted(
        k for k in store.list_keys(daily.ROWS_PREFIX) if k.endswith("/" + daily.ROWS_FILE)
    )
    for key in keys:
        data = store.get(key)
        if data is not None and not daily.decode_rows(data)["backfilled"].any():
            return _key_day(key)
    raise BackfillError(
        f"no_daily_rows: no {daily.ROWS_FILE} under {daily.ROWS_PREFIX} from the daily job"
    )


def backfill(  # noqa: PLR0913  (each injected edge and the run's context)
    *,
    fetch_day: daily.FetchDay,
    fetch_archive: FetchArchive,
    store: Store,
    sites: Sequence[str],
    tz: ZoneInfo,
    apply: bool,
) -> Outcome:
    first = first_daily_day(store)
    days = [first - timedelta(days=k) for k in range(BACKFILL_DAYS, 0, -1)]
    first_pm = days[0] - timedelta(days=1 + daily.PM_DAYS)
    last_pm = days[-1] - timedelta(days=2)
    pm = concat_hourly(
        fetch_day(first_pm + timedelta(days=k))[0] for k in range((last_pm - first_pm).days + 1)
    )
    stand_in = daily.as_measured(pm)
    weather = pd.concat([fetch_archive(site, days[0], first) for site in sites], ignore_index=True)
    kept = already = built = 0
    for target in days:
        rows = daily.daily_rows(stand_in, weather, target, sites=sites, tz=tz, backfilled=True)
        built += len(rows)
        if apply:
            created, _ = daily.keep_rows(store, target, rows)
        else:
            created = store.get(daily.rows_key(target)) is None
        kept, already = (kept + 1, already) if created else (kept, already + 1)
    return Outcome(first, days, kept, already, built)


def summary(out: Outcome, *, apply: bool) -> str:
    """The run's one log line: what it kept, or in a dry run what `--apply` would keep."""
    head = (
        f"backfill {out.days[0]} to {out.days[-1]} before {out.first_daily}: {out.rows} rows built"
    )
    if apply:
        return f"{head}, {out.kept} days kept, {out.already} already kept"
    return f"{head}, {out.kept} days to keep, {out.already} already kept (dry run, nothing written)"


def main(argv: Sequence[str] | None = None) -> int:  # pragma: no cover  (real edges only)
    import boto3  # noqa: PLC0415
    import httpx  # noqa: PLC0415

    from airwatch.config import get_settings  # noqa: PLC0415
    from airwatch.logutil import configure  # noqa: PLC0415
    from airwatch.observations.airnow import fetch_local_day  # noqa: PLC0415
    from airwatch.observations.sites import TRAINING_SITES  # noqa: PLC0415
    from airwatch.storage import S3Store  # noqa: PLC0415
    from airwatch.weather.openmeteo import Query, Source, fetch_hourly  # noqa: PLC0415

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="keep the rows (default: dry run)")
    args = parser.parse_args(argv)
    configure()
    settings = get_settings()
    session = boto3.Session(profile_name=settings.aws_profile, region_name=settings.aws_region)
    store = S3Store(session.client("s3"), settings.data_bucket)
    sites = tuple(TRAINING_SITES)
    with httpx.Client(timeout=60) as client:
        out = backfill(
            fetch_day=lambda d: fetch_local_day(client, d, settings.city_tz, sites),
            fetch_archive=lambda site, start, end: fetch_hourly(
                client,
                Query.for_site(Source.GFS_ARCHIVE, site, start, end),
                now=lambda: datetime.now(UTC),
            ),
            store=store,
            sites=sites,
            tz=settings.city_tz,
            apply=args.apply,
        )
    log.info("%s", summary(out, apply=args.apply))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

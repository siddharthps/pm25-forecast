"""AirNow history download (T22, #28; D-077): the training sites, 2019-05-28 to 2024-12-31, to S3.

    cd ~/code/pm25-forecast                                # always from the project folder
    AWS_PROFILE=pm25 uv run python scripts/airnow_bulk.py  # dry run: the plan, writes nothing
    uv run python scripts/airnow_bulk.py --time-days 2     # timing run: fetches, writes nothing
    AWS_PROFILE=pm25 uv run python scripts/airnow_bulk.py --apply  # fetch, upload; resumable

AWS access: your SSO profile (`aws sso login --profile pm25`). AirNow's hourly files are public,
so no key is needed. The logic is in airwatch.observations.airnow_bulk and tested there; this
script only wires the real edges: the HTTP client (paced), boto3 and the clock. It never prints
URLs or measurements.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from collections import Counter
from datetime import UTC, datetime, timedelta

import boto3
import httpx

from airwatch.config import get_settings
from airwatch.logutil import configure
from airwatch.observations.airnow import fetch_local_day
from airwatch.observations.airnow_bulk import (
    FIRST_DAY,
    LAST_DAY,
    Pacer,
    load_manifest,
    plan_parts,
    run_download,
)
from airwatch.observations.sites import TRAINING_SITES
from airwatch.storage import S3Store

PACE_S = 0.25

log = logging.getLogger("airnow_bulk")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--apply", action="store_true", help="fetch and upload")
    group.add_argument("--time-days", type=int, help="fetch the first N days, write nothing")
    args = parser.parse_args()
    configure()
    settings = get_settings()
    tz = settings.city_tz

    pace = Pacer(PACE_S, monotonic=time.monotonic, sleep=time.sleep)
    files = {"n": 0}

    def on_request(_request: httpx.Request) -> None:
        pace()
        files["n"] += 1

    client = httpx.Client(
        timeout=httpx.Timeout(60.0, connect=20.0), event_hooks={"request": [on_request]}
    )
    with client:
        if args.time_days:
            drops: Counter[str] = Counter()
            rows = 0
            start = time.monotonic()
            for i in range(args.time_days):
                df, day_drops = fetch_local_day(
                    client, FIRST_DAY + timedelta(days=i), tz, TRAINING_SITES
                )
                rows += len(df)
                drops.update(day_drops)
            took = time.monotonic() - start
            log.info(
                "%d days, %d files, %d rows in %.1f s (%.2f s per file); drops %s",
                args.time_days,
                files["n"],
                rows,
                took,
                took / max(files["n"], 1),
                dict(drops),
            )
            return 0

        session = boto3.Session(profile_name=settings.aws_profile, region_name=settings.aws_region)
        store = S3Store(session.client("s3"), settings.data_bucket)
        if not args.apply:
            parts = plan_parts(
                first_day=FIRST_DAY,
                last_day=LAST_DAY,
                manifest_parts=load_manifest(store)["parts"],
            )
            n_days = sum(len(p.days(FIRST_DAY, LAST_DAY)) for p in parts)
            log.info(
                "dry run: %d month(s), %d day(s) to fetch; nothing written", len(parts), n_days
            )
            return 0

        summary = run_download(
            store,
            lambda d: fetch_local_day(client, d, tz, TRAINING_SITES),
            first_day=FIRST_DAY,
            last_day=LAST_DAY,
            now=lambda: datetime.now(UTC),
        )
    log.info(
        "done: %d month(s), %d rows, %d files", summary.fetched_parts, summary.rows, files["n"]
    )
    return 0


if __name__ == "__main__":
    from botocore.exceptions import NoCredentialsError, SSOError, TokenRetrievalError

    try:
        sys.exit(main())
    except (TokenRetrievalError, SSOError, NoCredentialsError) as exc:
        log.error("AWS login needed (%s): run `aws sso login --profile pm25`", type(exc).__name__)
        sys.exit(3)

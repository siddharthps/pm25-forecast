"""#212's dry run on a real day: the daily run's own path with the final TCN, writing nothing.

The daily run forecasts with a model only once `models/production.json` exists, and promotion
waits for the owner's OK (D-066). This check runs `run_daily` itself, dry (`publish=False`),
against a read-only view of the private bucket in which the pointer to
`data/models/tcn_final.bin` (D-082's file, its sha256 checked) exists in memory only, and the
day's existing record is hidden so the run forecasts instead of reusing it. So the pointer
check, the file's load, the window read from the kept rows and the version-2 record are the
real ones (D-084), and nothing is written anywhere: every write the view is asked for raises.

    cd ~/code/pm25-forecast
    AWS_PROFILE=pm25 uv run python scripts/model_dry_run.py                         # latest due day
    AWS_PROFILE=pm25 uv run python scripts/model_dry_run.py --target-day 2026-12-08

It prints each monitor's TCN forecast, its padded days and persistence's beside it (a live
day, never a 2025 test number, D-008). It exits 1 on any problem: a fallback, another method
than `tcn`, a monitor missed, or a forecast that isn't a number from 0 to 1,000 ug/m3 (a broad
sanity band, not a quality check).
"""

from __future__ import annotations

import argparse
import hashlib
import logging
import math
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

__all__ = ["FINAL_RUN", "FINAL_SHA_PREFIX", "ReadOnlyStore", "WriteRefusedError", "problems"]

log = logging.getLogger("airwatch.model_dry_run")

MODEL_FILE = Path("data/models/tcn_final.bin")
FINAL_SHA_PREFIX = "f2d6c1f09e2d"
FINAL_RUN = "e3270f9e5de4479da67f04561dc9ef81"
SANE_HIGH = 1000.0


class WriteRefusedError(RuntimeError):
    """The dry run's view of a bucket was asked to write."""


class ReadOnlyStore:
    """A bucket seen through `extra` keys held in memory and `hidden` keys that read as absent.
    Every write raises, so the check can't change a bucket whatever the code under it does."""

    def __init__(self, base: Any, extra: Mapping[str, bytes], hidden: frozenset[str]) -> None:
        self.base, self.extra, self.hidden = base, dict(extra), hidden

    def get(self, key: str) -> bytes | None:
        if key in self.extra:
            return self.extra[key]
        if key in self.hidden:
            return None
        data: bytes | None = self.base.get(key)
        return data

    def list_keys(self, prefix: str) -> list[str]:
        seen = set(self.base.list_keys(prefix)) - self.hidden
        return sorted(seen | {k for k in self.extra if k.startswith(prefix)})

    def put(self, key: str, data: bytes) -> None:
        raise WriteRefusedError(f"dry run: refused a write of {len(data)} bytes to {key}")

    def create_if_absent(self, key: str, data: bytes) -> bool:
        raise WriteRefusedError(f"dry run: refused a write of {len(data)} bytes to {key}")


def problems(outcome: Any, sites: Sequence[str]) -> list[str]:
    """What makes the dry run's outcome fail the check; empty when it passes."""
    record = outcome.record
    found = []
    if outcome.status != "dry_run":
        found.append(f"status {outcome.status}, not dry_run")
    if outcome.fallback is not None:
        found.append(f"fell back to persistence ({outcome.fallback})")
    if record["method"] != "tcn":
        found.append(f"method {record['method']}, not tcn")
    forecast_sites = [f["site_id"] for f in record["forecasts"]]
    missed = sorted(set(sites) - set(forecast_sites))
    if missed:
        found.append(f"{len(missed)} monitor(s) without a forecast: {', '.join(missed)}")
    insane = [
        f["site_id"]
        for f in record["forecasts"]
        if not (math.isfinite(f["forecast_ug_m3"]) and 0 <= f["forecast_ug_m3"] <= SANE_HIGH)
    ]
    if insane:
        found.append(f"forecast outside 0 to {SANE_HIGH:g}: {', '.join(insane)}")
    return found


def _table(record: dict[str, Any]) -> str:
    persisted = {f["site_id"]: f["forecast_ug_m3"] for f in record["persistence"]["forecasts"]}
    lines = [f"{'monitor':<10} {'tcn':>8} {'padded':>7} {'persistence':>12}"]
    for f in record["forecasts"]:
        p = persisted.get(f["site_id"])
        shown = f"{p:12.2f}" if p is not None else f"{'none':>12}"
        lines.append(f"{f['site_id']:<10} {f['forecast_ug_m3']:8.2f} {f['padded_days']:7d} {shown}")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:  # pragma: no cover  (real edges only)
    import boto3  # noqa: PLC0415
    import httpx  # noqa: PLC0415

    from airwatch.config import get_settings  # noqa: PLC0415
    from airwatch.forecast.pointer import POINTER_KEY  # noqa: PLC0415
    from airwatch.forecast.record import record_key  # noqa: PLC0415
    from airwatch.forecast.run import failure_line, latest_target_day, run_daily  # noqa: PLC0415
    from airwatch.logutil import configure  # noqa: PLC0415
    from airwatch.observations.airnow import fetch_local_day  # noqa: PLC0415
    from airwatch.observations.sites import TRAINING_SITES  # noqa: PLC0415
    from airwatch.storage import S3Store  # noqa: PLC0415
    from airwatch.training.registry import build_pointer, encode_pointer  # noqa: PLC0415

    parser = argparse.ArgumentParser(description="The daily run with the final TCN, dry.")
    parser.add_argument("--target-day", type=date.fromisoformat, help="default: the latest due")
    args = parser.parse_args(argv)
    configure()

    data = MODEL_FILE.read_bytes()
    if not hashlib.sha256(data).hexdigest().startswith(FINAL_SHA_PREFIX):
        log.error("model_dry_run: %s is not D-082's file", MODEL_FILE)
        return 1
    settings = get_settings()
    now = datetime.now(UTC)
    target = args.target_day or latest_target_day(now)
    pointer = build_pointer(data, method="tcn", mlflow_run_id=FINAL_RUN, promoted_at=now)
    s3 = boto3.Session(profile_name=settings.aws_profile, region_name=settings.aws_region).client(
        "s3"
    )
    private = ReadOnlyStore(
        S3Store(s3, settings.data_bucket),
        {POINTER_KEY: encode_pointer(pointer), pointer["model_key"]: data},
        frozenset({record_key(target)}),
    )
    public = ReadOnlyStore(S3Store(s3, settings.public_bucket), {}, frozenset())
    with httpx.Client(timeout=60) as client:
        try:
            outcome = run_daily(
                target,
                fetch_day=lambda d: fetch_local_day(client, d, settings.city_tz, TRAINING_SITES),
                private=private,
                public=public,
                now=lambda: datetime.now(UTC),
                tz=settings.city_tz,
                sites=TRAINING_SITES,
                publish=False,
            )
        except Exception as exc:
            log.error(failure_line(target, exc))
            return 1
    setting = outcome.record["model"]["setting"]
    sys.stdout.write(f"{target}: {outcome.record['method']}, setting {setting}\n")
    sys.stdout.write(_table(outcome.record) + "\n")
    found = problems(outcome, TRAINING_SITES)
    for line in found:
        log.error("model_dry_run %s: %s", target, line)
    if not found:
        log.info("model_dry_run %s: every check passed", target)
    return 1 if found else 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

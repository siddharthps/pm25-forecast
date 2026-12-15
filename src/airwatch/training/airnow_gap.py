"""T22's AirNow-vs-AQS gap (#28; D-004, D-077): preliminary against validated, per monitor-day.

The AirNow side is every downloaded hour (`airwatch.observations.airnow_bulk`, 2019-05-28 to
2024-12-31) made into days by the label's own rule (`aqs.daily_means`: co-located instruments
averaged per hour, then at least 18 hours). The AQS side is the training labels themselves
(`run_cv.load_labels`). Both are raw: validation judges AirNow against each monitor's current
instrument, which would misjudge older years, and the labels aren't validated either.

The summary pairs monitor-days with both, and counts the days in only one source. Its
`airnow_vs_aqs_mae_gap` (the mean absolute difference) is `results.json`'s key, which #79's
writer copies; the signed mean says whether AirNow reads high or low. Years are descriptive only.

    AWS_PROFILE=pm25 uv run python -m airwatch.training.airnow_gap   # after the download
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

from airwatch.errors import ReportableError
from airwatch.observations.airnow_bulk import (
    FIRST_DAY,
    LAST_DAY,
    Bucket,
    load_manifest,
    plan_parts,
)
from airwatch.observations.aqs import daily_means
from airwatch.observations.schema import HOURLY_COLUMNS, concat_hourly

__all__ = [
    "IncompleteDownloadError",
    "NoPairsError",
    "load_airnow",
    "measure",
]

log = logging.getLogger(__name__)

REPORT_DIR = Path("data/reports/skew")
KEYS = ["site_id", "target_day"]


class IncompleteDownloadError(ReportableError):
    """The AirNow download isn't complete, or a file doesn't match its manifest entry."""


class NoPairsError(ReportableError):
    """No monitor-day has both an AirNow day and an AQS label."""


def load_airnow(store: Bucket) -> pd.DataFrame:
    """Every recorded AirNow month, each checked against its manifest checksum."""
    manifest = load_manifest(store)
    missing = plan_parts(first_day=FIRST_DAY, last_day=LAST_DAY, manifest_parts=manifest["parts"])
    if missing:
        first = f"{missing[0].year}-{missing[0].month:02d}"
        raise IncompleteDownloadError(f"{len(missing)} month(s) not downloaded yet, from {first}")
    frames = []
    for key, entry in sorted(manifest["parts"].items()):
        raw = store.get(key)
        if raw is None or hashlib.sha256(raw).hexdigest() != entry["sha256"]:
            raise IncompleteDownloadError(f"{key} is missing or fails its checksum")
        frames.append(pd.read_parquet(io.BytesIO(raw), engine="pyarrow").astype(HOURLY_COLUMNS))
    return concat_hourly(frames)


def measure(airnow_hourly: pd.DataFrame, aqs_labels: pd.DataFrame, tz: ZoneInfo) -> dict[str, Any]:
    """The D-077 gap over every monitor-day with both an AirNow day and an AQS label."""
    days = daily_means(airnow_hourly, tz).rename(
        columns={"date_local": "target_day", "mean_ug_m3": "airnow"}
    )
    local = airnow_hourly["time_utc"].dt.tz_convert(tz).dt.date
    outside = int(((local < FIRST_DAY) | (local > LAST_DAY)).sum())
    if outside:
        raise ReportableError(f"{outside} AirNow hour(s) outside {FIRST_DAY} to {LAST_DAY}")
    aqs = aqs_labels[aqs_labels["target_day"].between(FIRST_DAY, LAST_DAY)]
    both = days[[*KEYS, "airnow"]].merge(aqs[[*KEYS, "label"]], on=KEYS, how="outer")
    pairs = both.dropna(subset=["airnow", "label"])
    if pairs.empty:
        raise NoPairsError("no monitor-day has both an AirNow day and an AQS label")
    gap = pairs["airnow"] - pairs["label"]
    years = pd.to_datetime(pairs["target_day"]).dt.year.astype(str)
    by_year = {
        year: {"monitor_days": len(g), "mae_gap": float(g.abs().mean())}
        for year, g in gap.groupby(years)
    }
    return {
        "monitor_days": len(pairs),
        "first_day": min(pairs["target_day"]).isoformat(),
        "last_day": max(pairs["target_day"]).isoformat(),
        "airnow_vs_aqs_mae_gap": float(gap.abs().mean()),
        "airnow_vs_aqs_mean_signed_gap": float(gap.mean()),
        "only_airnow": int(both["label"].isna().sum()),
        "only_aqs": int(both["airnow"].isna().sum()),
        "by_year": by_year,
    }


def _markdown(summary: dict[str, Any]) -> str:
    lines = [
        "# AirNow against AQS, per monitor-day (D-077)",
        "",
        f"{summary['monitor_days']} monitor-days, {summary['first_day']} to {summary['last_day']}: "
        f"mean absolute gap {summary['airnow_vs_aqs_mae_gap']:.3f}, "
        f"mean signed gap (AirNow minus AQS) {summary['airnow_vs_aqs_mean_signed_gap']:.3f}. "
        f"Only AirNow {summary['only_airnow']}, only AQS {summary['only_aqs']}.",
        "",
        "| Year | Monitor-days | Mean absolute gap |",
        "| --- | ---: | ---: |",
        *(
            f"| {y} | {v['monitor_days']} | {v['mae_gap']:.3f} |"
            for y, v in summary["by_year"].items()
        ),
        "",
    ]
    return "\n".join(lines)


def main() -> int:  # pragma: no cover  (pure wiring: a read-only report)
    import boto3  # noqa: PLC0415

    from airwatch.config import get_settings  # noqa: PLC0415
    from airwatch.logutil import configure  # noqa: PLC0415
    from airwatch.storage import S3Store  # noqa: PLC0415
    from airwatch.training.run_cv import load_labels  # noqa: PLC0415

    configure()
    settings = get_settings()
    session = boto3.Session(profile_name=settings.aws_profile, region_name=settings.aws_region)
    store = S3Store(session.client("s3"), settings.data_bucket)
    summary = measure(load_airnow(store), load_labels(store, settings.city_tz), settings.city_tz)
    summary["computed_at_utc"] = datetime.now(UTC).isoformat(timespec="seconds")
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    (REPORT_DIR / "airnow.json").write_bytes((json.dumps(summary, indent=1) + "\n").encode())
    (REPORT_DIR / "airnow.md").write_bytes(_markdown(summary).encode("utf-8"))
    log.info("%d monitor-days paired; report %s", summary["monitor_days"], REPORT_DIR / "airnow.md")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

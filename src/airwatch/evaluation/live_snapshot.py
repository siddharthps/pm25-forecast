"""The live snapshot: `results.json`'s live keys and chart 3's data (#366; D-044, D-092, D-114).

Built once, as of the end of T29's window, from the daily records, scores and CAMS saves in the
private bucket and the frozen climatology table. It reads only days up to the as-of date.

- **The headline model's days** run from its first record (the first whose `method` names it) to
  the as-of date. A day issued by anything else (a fallback to persistence) is left out of every
  number and named in the report; a day without a record is an empty calendar day (D-078); a
  record without a score refuses the snapshot, naming the day, as the snapshot runs once.
- **One common set of monitor-days** for the model's MAE and all three comparisons: `track`'s
  rule (D-097), so each baseline's MAE minus the model's is the gap. Each gap has D-045's
  interval and verdict; the dates are 2026, so no key (D-091).
- **The launch period:** every persistence day before the model's first, its MAE pooled over every
  monitor-day its scores hold. Nothing is compared there.
- **Chart 3** is `charts.live` over every scored day up to the as-of date (D-092).

The report goes to `data/reports/live/snapshot.json` first: a second run on the same inputs
changes no byte, and one that would write a different report is refused. Then chart 3's file,
then the live keys into `results.json` (`results.write_live`, which changes nothing else).

    AWS_PROFILE=pm25 uv run python -m airwatch.evaluation.live_snapshot --as-of 2026-12-23
"""

from __future__ import annotations

import argparse
import json
import logging
import re
from collections.abc import Sequence
from datetime import date, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from airwatch.errors import ReportableError
from airwatch.evaluation import charts, results
from airwatch.evaluation.bootstrap import RESAMPLES, mae_gap_interval
from airwatch.forecast import track
from airwatch.forecast.record import SCORE_PREFIX
from airwatch.training import climatology_table

if TYPE_CHECKING:
    from airwatch.config import Settings
    from airwatch.forecast.record import Store

__all__ = ["LAUNCH_METHOD", "build", "load", "main", "run", "save_report"]

log = logging.getLogger(__name__)

LAUNCH_METHOD = "persistence"
RECORDS_PREFIX = "records/"
KEY_DAY = re.compile(r"forecast_date=(\d{4}-\d{2}-\d{2})/")


class LiveSnapshotError(ReportableError):
    """The snapshot can't be built as asked; the message names days, methods and counts."""

    def __init__(self, message: str) -> None:
        super().__init__(f"live snapshot: {message}")


def _by_day(
    scores: Sequence[dict[str, Any]], records: dict[str, dict[str, Any]], as_of: date
) -> dict[str, dict[str, Any]]:
    by_day: dict[str, dict[str, Any]] = {}
    for s in scores:
        d = s["forecast_date"]
        if d in by_day:
            raise LiveSnapshotError(f"{d} scored twice")
        by_day[d] = s
    late = sum(date.fromisoformat(d) > as_of for d in by_day.keys() | records.keys())
    if late:
        raise LiveSnapshotError(f"{late} days after {as_of.isoformat()}")
    for d in sorted(by_day):
        if d not in records:
            raise LiveSnapshotError(f"{d} has a score but no record")
        said, issued = track.method_of(by_day[d]), records[d]["method"]
        if said != issued:
            raise LiveSnapshotError(f"{d}'s score says {said}, its record {issued}")
    return by_day


def _mean(values: list[float]) -> float:
    return float(np.mean(values))


def build(  # noqa: PLR0913  (the four inputs, the as-of date, the headline and D-045's resamples)
    scores: Sequence[dict[str, Any]],
    records: dict[str, dict[str, Any]],
    cams: dict[str, dict[str, Any]],
    table: climatology_table.Values,
    *,
    as_of: date,
    headline: str,
    resamples: int = RESAMPLES,
) -> dict[str, Any]:
    """The snapshot's report, unrounded: the model's period and comparisons, the launch period."""
    by_day = _by_day(scores, records, as_of)
    issued = sorted(d for d, r in records.items() if r["method"] == headline)
    if not issued:
        raise LiveSnapshotError(f"no record issued by {headline} up to {as_of.isoformat()}")
    first = issued[0]
    launch = sorted(d for d, r in records.items() if d < first and r["method"] == LAUNCH_METHOD)
    counted = set(issued) | set(launch)
    unscored = [d for d in sorted(counted) if d not in by_day]
    if unscored:
        raise LiveSnapshotError(f"no score yet for {', '.join(unscored)} (D-114)")
    left_out = [
        {"day": d, "method": r["method"]} for d, r in sorted(records.items()) if d not in counted
    ]
    start = date.fromisoformat(first)
    span = [(start + timedelta(days=k)).isoformat() for k in range((as_of - start).days + 1)]

    dates: list[date] = []
    errors: dict[str, list[float]] = {f: [] for f in track.FORECASTERS}
    days_scored = 0
    for d in issued:
        rows = track.common_errors(by_day[d], records[d], cams.get(d), table)
        days_scored += bool(rows)
        dates.extend([date.fromisoformat(d)] * len(rows))
        for f in track.FORECASTERS:
            errors[f].extend(r[f] for r in rows)
    if not dates:
        raise LiveSnapshotError(f"no common monitor-day on {headline}'s days (D-114)")
    model_vs = {}
    for name in results.FORECASTERS:
        gap = mae_gap_interval(dates, errors[name], errors["issued"], resamples=resamples)
        model_vs[name] = {
            "mae": _mean(errors[name]),
            "gap": gap.gap,
            "ci_low": gap.low,
            "ci_high": gap.high,
            "verdict": gap.verdict,
        }

    if not launch:
        raise LiveSnapshotError(f"no launch period before {first}")
    launch_errors = [
        abs(float(m["forecast_ug_m3"]) - float(m["actual_ug_m3"]))
        for d in launch
        for m in by_day[d]["monitors"]
    ]
    if not launch_errors:
        raise LiveSnapshotError("the launch period has no scored monitor-day")
    return {
        "as_of": as_of.isoformat(),
        "headline": headline,
        "model": {"first_day": first, "days_scored": days_scored, "mae": _mean(errors["issued"])},
        "model_vs": model_vs,
        "launch_period": {
            "first_day": launch[0],
            "days_scored": sum(bool(by_day[d]["monitors"]) for d in launch),
            "mae": _mean(launch_errors),
        },
        "common_monitor_days": len(dates),
        "left_out": left_out,
        "empty_days": [d for d in span if d not in records],
    }


def _read(private: Store, prefix: str, suffix: str, as_of: date) -> dict[str, dict[str, Any]]:
    out = {}
    for key in private.list_keys(prefix):
        found = KEY_DAY.search(key)
        if not key.endswith(suffix) or found is None or date.fromisoformat(found[1]) > as_of:
            continue
        raw = private.get(key)
        if raw is None:
            continue
        data: dict[str, Any] = json.loads(raw)
        if data["forecast_date"] != found[1]:
            raise LiveSnapshotError(f"{key} holds {data['forecast_date']}")
        out[found[1]] = data
    return out


def load(
    private: Store, as_of: date
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Every score, record and CAMS save dated up to `as_of`; later keys are never read."""
    scores = _read(private, SCORE_PREFIX, track.SCORE_FILE, as_of)
    records = _read(private, RECORDS_PREFIX, track.RECORD_FILE, as_of)
    cams = _read(private, RECORDS_PREFIX, track.CAMS_FILE, as_of)
    return [scores[d] for d in sorted(scores)], records, cams


def save_report(report: dict[str, Any], reports_dir: Path = results.REPORTS) -> Path:
    """Write the report once: the same bytes again pass, different ones are refused."""
    path = reports_dir / results.LIVE_REPORT
    data = (json.dumps(report, indent=2) + "\n").encode("utf-8")
    if path.exists():
        if path.read_bytes() != data:
            raise LiveSnapshotError(
                f"{results.LIVE_REPORT} exists and differs; the snapshot runs once (D-114)"
            )
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _results_on_disk(results_dir: Path) -> dict[str, Any]:
    path = results_dir / "results.json"
    if not path.is_file():
        raise ReportableError("results.json missing: run the results first")
    disk: dict[str, Any] = json.loads(path.read_bytes())
    return disk


def run(  # noqa: PLR0913  (the store, the as-of date, the headline, the table and the two folders)
    private: Store,
    *,
    as_of: date,
    headline: str,
    table: climatology_table.Values,
    reports_dir: Path = results.REPORTS,
    results_dir: Path = results.RESULTS_DIR,
) -> list[Path]:
    """Build the snapshot and write its report, chart 3's file and the live keys, in that order."""
    scores, records, cams = load(private, as_of)
    report = build(scores, records, cams, table, as_of=as_of, headline=headline)
    chart = charts.live(scores, as_of=as_of)
    charts.check("chart_live.json", chart)
    disk = _results_on_disk(results_dir)
    results.check({**disk, "live": results.live_section(report)})
    report_path = save_report(report, reports_dir)
    chart_path = charts.write("chart_live.json", chart, results_dir)
    results_path = results.write_live(results.with_live(disk, reports_dir), results_dir)
    return [report_path, chart_path, results_path]


def _private_store(settings: Settings) -> Store:
    import boto3  # noqa: PLC0415

    from airwatch.storage import S3Store  # noqa: PLC0415

    session = boto3.Session(profile_name=settings.aws_profile, region_name=settings.aws_region)
    return S3Store(session.client("s3"), settings.data_bucket)


def main(argv: Sequence[str] | None = None) -> int:
    """`--as-of D`: build the snapshot from the private bucket, for `results.json`'s headline."""
    from airwatch.config import get_settings  # noqa: PLC0415
    from airwatch.logutil import configure  # noqa: PLC0415

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    args = parser.parse_args(argv)
    configure()
    try:
        disk = _results_on_disk(results.RESULTS_DIR)
        paths = run(
            _private_store(get_settings()),
            as_of=args.as_of,
            headline=str(disk["headline"]["model"]),
            table=climatology_table.load(),
        )
    except ReportableError as exc:
        log.error("live snapshot not written: %s", exc)
        return 1
    log.info("wrote %s", ", ".join(p.as_posix() for p in paths))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

"""The weekly drift check: the report, its record, the flag and the public verdict (#234; D-088).

Each Monday (the deployment's schedule) the check compares the kept feature rows of the
`drift.WINDOW_DAYS` days ending on the run day with the frozen reference's same season, by the
frozen rule and thresholds (D-086). Only rows with every numeric input count, as in the
calibration; a window short of `drift.MIN_DAYS` days isn't scored, and is recorded and
published as `short`, so a gap shows instead of hiding.

In order, each create-once, so a retry or a rerun never acts twice and a failure stops every
step after it:

1. the private report (Evidently's HTML) and then its summary, `reports/drift/week=<run day>/`;
   the summary is the durable record, so a rerun reuses it and builds nothing;
2. on a flag, the flag file the watchdog relays (`reports/flags/drift/week=<run day>/`), with
   column names and counts only, never a value (#56);
3. the public verdict, `drift/latest.json`: each column's distance, threshold and verdict, the
   flag and D-025's preliminary notice, through the strict schema and the secret scan, and
   never back to an earlier week. The full report stays private (owner's choice, 2026-12-08).

A dry run builds the same verdict and writes nothing. The report builder is injected: the real
one (`evidently_build`) loads Evidently, which only the weekly deployment installs.
"""

import json
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

import pandas as pd

from airwatch.features.daily import load_rows
from airwatch.forecast.publish import check_public
from airwatch.forecast.record import Store
from airwatch.monitoring import drift, flags
from airwatch.monitoring.drift import DriftRuleError
from airwatch.timeutil import ensure_utc

__all__ = [
    "NOTICE",
    "PUBLIC_KEY",
    "RULE",
    "Build",
    "Built",
    "WeeklyOutcome",
    "encode",
    "evidently_build",
    "flag_body",
    "flag_key",
    "html_key",
    "judge",
    "public_payload",
    "run",
    "summary_key",
    "window",
]

PREFIX = "reports/drift/"
PUBLIC_KEY = "drift/latest.json"
RULE = "D-086"
SCHEMA = "drift_latest"
VERSION = 1
PLACES = 4
NOTICE = (
    "Inputs are AirNow data: preliminary, not validated. An experimental check of the model's "
    "inputs, not an official air quality product."
)


@dataclass(frozen=True)
class Built:
    """What a report gives: each column's distance, how many it calls drifted, its HTML."""

    distances: Mapping[str, float]
    drift_count: int
    html: bytes


Build = Callable[[pd.DataFrame, pd.DataFrame, Mapping[str, float]], Built]


@dataclass(frozen=True)
class WeeklyOutcome:
    summary: dict[str, Any]
    flag: bool
    written: tuple[str, ...]
    published: bool
    html: bytes | None = None
    """The report a dry run built, for a local save; None otherwise."""


def summary_key(run_day: date) -> str:
    return f"{PREFIX}week={run_day.isoformat()}/summary.json"


def html_key(run_day: date) -> str:
    return f"{PREFIX}week={run_day.isoformat()}/report.html"


def flag_key(run_day: date) -> str:
    return f"{flags.PREFIX}drift/week={run_day.isoformat()}/flag.json"


def evidently_build(
    reference: pd.DataFrame, current: pd.DataFrame, thresholds: Mapping[str, float]
) -> Built:
    """Evidently's report on the frozen rule (loads Evidently)."""
    snapshot = drift.report(reference, current, thresholds)
    return Built(
        distances=drift.report_distances(snapshot),
        drift_count=drift.report_drift_count(snapshot),
        html=snapshot.get_html_str(as_iframe=False).encode("utf-8"),
    )


def window(private: Store, run_day: date) -> pd.DataFrame:
    """The complete kept rows of the `drift.WINDOW_DAYS` days ending on `run_day`."""
    rows = load_rows(private, run_day, days=drift.WINDOW_DAYS)
    if rows.empty:
        return rows
    return drift.complete_rows(drift.current_window(rows, run_day))


def _window_info(current: pd.DataFrame, run_day: date) -> dict[str, Any]:
    days = drift.window_days(current) if not current.empty else 0
    return {
        "first": (run_day - timedelta(days=drift.WINDOW_DAYS - 1)).isoformat(),
        "last": run_day.isoformat(),
        "days": days,
        "rows": len(current),
        "min_days": drift.MIN_DAYS,
    }


def _finite(distances: Mapping[str, float]) -> None:
    for column in drift.DRIFT_COLUMNS:
        value = distances.get(column)
        if value is not None and not math.isfinite(value):
            raise DriftRuleError(f"the distance for {column} is not a finite number")


def judge(
    reference: pd.DataFrame,
    current: pd.DataFrame,
    *,
    run_day: date,
    thresholds: Mapping[str, float],
    build: Build,
) -> tuple[dict[str, Any], bytes | None]:
    """The week's summary, and the report's HTML if the window was long enough to score."""
    info = _window_info(current, run_day)
    summary: dict[str, Any] = {
        "version": VERSION,
        "decision": RULE,
        "run_day": run_day.isoformat(),
        "window": info,
    }
    if info["days"] < drift.MIN_DAYS:
        return summary | {"status": "short", "columns": [], "drifted": [], "flag": False}, None
    built = build(drift.season_reference(reference, run_day), current, thresholds)
    _finite(built.distances)
    columns = drift.drifted(built.distances, thresholds)
    if built.drift_count != len(columns):
        raise DriftRuleError(
            f"the report calls {built.drift_count} columns drifted, the rule {len(columns)}"
        )
    rows = [
        {
            "column": c,
            "distance": float(built.distances[c]),
            "threshold": float(thresholds[c]),
            "drifted": c in columns,
        }
        for c in drift.DRIFT_COLUMNS
    ]
    verdict = {"status": "scored", "columns": rows, "drifted": list(columns)}
    return summary | verdict | {"flag": drift.is_flag(columns)}, built.html


def public_payload(summary: Mapping[str, Any]) -> dict[str, Any]:
    """The public verdict: derived values only, labelled preliminary (D-025)."""
    info = summary["window"]
    return {
        "version": VERSION,
        "run_day": summary["run_day"],
        "window": {k: info[k] for k in ("first", "last", "days", "min_days")},
        "status": summary["status"],
        "columns": [
            {
                "column": c["column"],
                "distance": round(c["distance"], PLACES),
                "threshold": round(c["threshold"], PLACES),
                "drifted": c["drifted"],
            }
            for c in summary["columns"]
        ],
        "drifted": list(summary["drifted"]),
        "flag": summary["flag"],
        "rule": summary["decision"],
        "preliminary": True,
        "notice": NOTICE,
    }


def encode(data: Mapping[str, Any]) -> bytes:
    return (json.dumps(data, indent=2, sort_keys=True) + "\n").encode("utf-8")


def flag_body(summary: Mapping[str, Any], written_at: datetime) -> dict[str, Any]:
    return {
        "kind": "drift",
        "run_day": summary["run_day"],
        "columns": list(summary["drifted"]),
        "count": len(summary["drifted"]),
        "rule": summary["decision"],
        "written_at_utc": ensure_utc(written_at).isoformat(),
    }


def _publish(public: Store, payload: dict[str, Any]) -> bool:
    check_public(payload, SCHEMA)
    data = encode(payload)
    stored = public.get(PUBLIC_KEY)
    if stored is not None:
        if stored == data:
            return False
        if json.loads(stored)["run_day"] > payload["run_day"]:
            return False
    public.put(PUBLIC_KEY, data)
    return True


def _record(
    private: Store, run_day: date, summary: dict[str, Any], html: bytes | None
) -> tuple[dict[str, Any], list[str]]:
    written = []
    if html is not None and private.create_if_absent(html_key(run_day), html):
        written.append(html_key(run_day))
    if private.create_if_absent(summary_key(run_day), encode(summary)):
        written.append(summary_key(run_day))
        return summary, written
    stored = private.get(summary_key(run_day))
    if stored is None:
        raise DriftRuleError(f"{summary_key(run_day)} exists but can't be read")
    return json.loads(stored), written


def run(  # noqa: PLR0913  (each argument is one injected edge or the run's context)
    private: Store,
    public: Store,
    *,
    run_day: date,
    reference: pd.DataFrame,
    thresholds: Mapping[str, float],
    build: Build,
    written_at: datetime,
    write: bool,
) -> WeeklyOutcome:
    """The week's check, recorded, flagged and published in that order; `write=False` writes
    nothing."""
    stored = private.get(summary_key(run_day))
    if stored is not None:
        summary: dict[str, Any] = json.loads(stored)
        html = None
    else:
        current = window(private, run_day)
        judged, html = judge(
            reference, current, run_day=run_day, thresholds=thresholds, build=build
        )
        summary = judged | {"written_at_utc": ensure_utc(written_at).isoformat()}
    payload = public_payload(summary)
    check_public(payload, SCHEMA)
    if not write:
        return WeeklyOutcome(
            summary=summary, flag=summary["flag"], written=(), published=False, html=html
        )
    written: list[str] = []
    if stored is None:
        summary, written = _record(private, run_day, summary, html)
    if summary["flag"] and private.create_if_absent(
        flag_key(run_day), encode(flag_body(summary, written_at))
    ):
        written.append(flag_key(run_day))
    published = _publish(public, public_payload(summary))
    return WeeklyOutcome(
        summary=summary,
        flag=summary["flag"],
        written=tuple(written),
        published=published,
    )

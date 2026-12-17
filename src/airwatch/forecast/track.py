"""track.json: the live record against the three baselines (#279, T25b; D-044, D-092, D-097).

Rebuilt by each run from immutable inputs only (no private write): each score's actuals, each
record's issued and persistence forecasts, each CAMS save, and the frozen climatology table.

- **Each scored day,** oldest first: chart 3's city means and the score's own MAE (`city_day`,
  the one home of that definition, which `charts.live` also uses), and each forecaster's MAE on
  the day's **common monitor-days**, where the issued forecast, persistence, CAMS (a daily mean,
  so all 24 hours) and climatology all have a value. No line can look better by skipping a
  hard day.
- **The rolling MAE** pools the common monitor-days of the last 7 calendar days. A point exists
  only when each of the 7 days has a score of the same forecaster and at least one common
  monitor-day, so the line restarts when the forecaster changes (D-044's split) and never rests
  on fewer days than it says.
- Values are kept unrounded until the public file, which rounds to 2 decimals.

A version-1 record (persistence only) has no `persistence` field: what it issued *was*
persistence. Live scores are preliminary (AirNow).
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

import numpy as np

from airwatch.forecast.publish import check_public, encode_public
from airwatch.forecast.record import SCORE_PREFIX
from airwatch.training import climatology_table

if TYPE_CHECKING:
    from collections.abc import Sequence

    from airwatch.forecast.record import Store

__all__ = [
    "FORECASTERS",
    "TRACK_KEY",
    "WINDOW_DAYS",
    "build",
    "city_day",
    "common_errors",
    "method_of",
    "publish_track",
]

TRACK_KEY = "track.json"
TRACK_VERSION = 1
WINDOW_DAYS = 7
FORECASTERS = ("issued", "persistence", "cams", "climatology")
RECORD_FILE = "/forecast.json"
SCORE_FILE = "/score.json"
CAMS_FILE = "/cams.json"


def _mean(values: list[float]) -> float | None:
    return float(np.mean(values)) if values else None


def method_of(score: dict[str, Any]) -> str:
    """Who issued the scored day. A score written before #233 (2026-12-08) names none: every
    such day was issued by persistence, as `score.py` defaults (17 of 17 real days, 2026-12-10)."""
    method: str = score.get("method", "persistence")
    return method


def city_day(score: dict[str, Any]) -> dict[str, Any]:
    """Chart 3's day (D-092): the city means over the scored monitors and the score's MAE."""
    monitors = score["monitors"]
    return {
        "day": score["forecast_date"],
        "method": method_of(score),
        "monitors": len(monitors),
        "forecast_mean": _mean([m["forecast_ug_m3"] for m in monitors]),
        "actual_mean": _mean([m["actual_ug_m3"] for m in monitors]),
        "mae": score["city"]["mae_ug_m3"],
    }


def _by_site(forecasts: list[dict[str, Any]]) -> dict[str, float]:
    return {f["site_id"]: float(f["forecast_ug_m3"]) for f in forecasts}


def common_errors(
    score: dict[str, Any],
    record: dict[str, Any],
    cams: dict[str, Any] | None,
    table: climatology_table.Values,
) -> list[dict[str, float]]:
    """Each common monitor-day's absolute error per forecaster."""
    kept = _by_site(record.get("persistence", record)["forecasts"])
    cams_means = {s: m["mean_ug_m3"] for s, m in (cams or {}).get("monitors", {}).items()}
    day = date.fromisoformat(score["forecast_date"])
    rows = []
    for m in score["monitors"]:
        site = m["site_id"]
        values = {
            "issued": float(m["forecast_ug_m3"]),
            "persistence": kept.get(site),
            "cams": cams_means.get(site),
            "climatology": climatology_table.lookup(table, site, day),
        }
        present = {k: v for k, v in values.items() if v is not None}
        if len(present) == len(FORECASTERS):
            actual = float(m["actual_ug_m3"])
            rows.append({k: abs(float(v) - actual) for k, v in present.items()})
    return rows


def _pooled(rows: list[dict[str, float]]) -> dict[str, float | None]:
    return {k: _mean([r[k] for r in rows]) for k in FORECASTERS}


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 2)


def _rounded(maes: dict[str, float | None]) -> dict[str, float | None]:
    return {k: _round(v) for k, v in maes.items()}


def build(
    scores: Sequence[dict[str, Any]],
    records: dict[str, dict[str, Any]],
    cams: dict[str, dict[str, Any]],
    table: climatology_table.Values,
) -> dict[str, Any]:
    """The public payload from every score, with its record, CAMS save and the table."""
    ordered = sorted(scores, key=lambda s: str(s["forecast_date"]))
    errors: dict[str, list[dict[str, float]]] = {}
    days = []
    for s in ordered:
        d = s["forecast_date"]
        rows = common_errors(s, records[d], cams.get(d), table)
        errors[d] = rows
        city = city_day(s)
        days.append(
            city
            | {
                "forecast_mean": _round(city["forecast_mean"]),
                "actual_mean": _round(city["actual_mean"]),
                "mae": _round(city["mae"]),
                "common": len(rows),
                "mae_common": _rounded(_pooled(rows)),
            }
        )
    method = {s["forecast_date"]: method_of(s) for s in ordered}
    rolling = []
    for s in ordered:
        end = date.fromisoformat(s["forecast_date"])
        window = [(end - timedelta(days=k)).isoformat() for k in range(WINDOW_DAYS)]
        if all(method.get(w) == method[s["forecast_date"]] and errors.get(w) for w in window):
            pool = [r for w in window for r in errors[w]]
            rolling.append(
                {
                    "day": s["forecast_date"],
                    "method": method[s["forecast_date"]],
                    "monitor_days": len(pool),
                    "mae": _rounded(_pooled(pool)),
                }
            )
    return {
        "version": TRACK_VERSION,
        "preliminary": True,
        "actual_source": "airnow",
        "window_days": WINDOW_DAYS,
        "forecasters": list(FORECASTERS),
        "days": days,
        "rolling": rolling,
    }


def _read_all(private: Store, prefix: str, suffix: str) -> dict[str, dict[str, Any]]:
    out = {}
    for key in private.list_keys(prefix):
        raw = private.get(key) if key.endswith(suffix) else None
        if raw is not None:
            data = json.loads(raw)
            out[data["forecast_date"]] = data
    return out


def publish_track(
    public: Store, private: Store, *, table: climatology_table.Values | None = None
) -> bool:
    """Rebuild `track.json` from the private store. True if it changed; a refusal writes nothing."""
    scores = _read_all(private, SCORE_PREFIX, SCORE_FILE)
    records = _read_all(private, "records/", RECORD_FILE)
    cams = _read_all(private, "records/", CAMS_FILE)
    payload = build(
        list(scores.values()),
        records,
        cams,
        table if table is not None else climatology_table.load(),
    )
    check_public(payload, "track")
    data = encode_public(payload)
    if public.get(TRACK_KEY) == data:
        return False
    public.put(TRACK_KEY, data)
    return True

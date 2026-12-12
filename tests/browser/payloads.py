"""The public files the page reads, built by the pipeline's own functions (#280, D-098).

Each payload is what the run would publish from these synthetic private inputs, and passes its
schema and the secret scan, so a fixture can't drift from the files the bucket gets. The inputs
are the widest case the page must fit: every AQI category up to Hazardous and past AQI 500,
the longest monitor and category names, a monitor with no forecast, more history days than the
page shows, a drift verdict on every input with several drifted, and a track record longer than
its charts show, with a persistence launch, a change to the model and an unscored day.
"""

from datetime import date, timedelta
from pathlib import Path
from typing import Any

from airwatch.forecast import publish, track
from airwatch.forecast.publish import check_public, encode_public
from airwatch.monitoring import drift, weekly
from airwatch.observations.sites import SITE_NAMES
from airwatch.training import climatology_table

FORECAST_DAY = date(2026, 12, 11)
HISTORY_DAYS = 16
TRACK_DAYS = 70
MODEL_DAYS = 40
UNSCORED_BACK = 20
METHOD = "tcn"
LAUNCH_METHOD = "persistence"
SITES = tuple(SITE_NAMES)
NO_FORECAST = "040210001"
FORECASTS = dict(
    zip(
        (s for s in SITES if s != NO_FORECAST),
        (612.0, 312.4, 180.6, 90.3, 45.1, 22.0, 8.9, 4.2, 0.0),
        strict=True,
    )
)
DRIFTED = drift.DRIFT_COLUMNS[::3]

FILES = {
    publish.LATEST_KEY: "latest",
    publish.HISTORY_KEY: "history",
    track.TRACK_KEY: "track",
    weekly.PUBLIC_KEY: weekly.SCHEMA,
}


def _day(back: int) -> str:
    return (FORECAST_DAY - timedelta(days=back)).isoformat()


def _issued_at(day: str) -> str:
    return f"{(date.fromisoformat(day) - timedelta(days=1)).isoformat()}T13:00:00+00:00"


def _record(day: str, shift: float) -> dict[str, Any]:
    forecasts: list[dict[str, Any]] = [
        {"site_id": s, "forecast_ug_m3": v + shift} for s, v in FORECASTS.items()
    ]
    return {
        "forecast_date": day,
        "issued_at_utc": _issued_at(day),
        "method": METHOD,
        "forecasts": forecasts,
        "no_forecast": [{"site_id": NO_FORECAST}],
        "persistence": {
            "forecasts": [{**f, "forecast_ug_m3": f["forecast_ug_m3"] * 0.9} for f in forecasts]
        },
    }


def _launch_record(day: str, shift: float) -> dict[str, Any]:
    """A launch day's record: persistence issued it, so it has no `persistence` field."""
    record = _record(day, shift)
    del record["persistence"]
    return record | {"method": LAUNCH_METHOD}


def track_records() -> list[dict[str, Any]]:
    """The track's scored days, oldest first: a persistence launch, then the model, one day
    unscored among the model's, more days than the charts show."""
    return [
        (_launch_record if back > MODEL_DAYS else _record)(_day(back), shift=back / 10)
        for back in range(TRACK_DAYS, 0, -1)
        if back != UNSCORED_BACK
    ]


def _score(record: dict[str, Any]) -> dict[str, Any]:
    monitors = [
        {
            "site_id": f["site_id"],
            "forecast_ug_m3": f["forecast_ug_m3"],
            "actual_ug_m3": f["forecast_ug_m3"] * 1.1 + 1.0,
            "error_ug_m3": -(f["forecast_ug_m3"] * 0.1 + 1.0),
        }
        for f in record["forecasts"]
    ]
    errors = [m["error_ug_m3"] for m in monitors]
    return {
        "forecast_date": record["forecast_date"],
        "method": record["method"],
        "monitors": monitors,
        "no_actual": [{"site_id": NO_FORECAST}],
        "city": {
            "n_scored": len(monitors),
            "mae_ug_m3": sum(abs(e) for e in errors) / len(errors),
            "bias_ug_m3": sum(errors) / len(errors),
        },
    }


def _cams(day: str) -> dict[str, Any]:
    return {
        "forecast_date": day,
        "monitors": {s: {"mean_ug_m3": v * 0.8 + 2.0} for s, v in FORECASTS.items()},
    }


def _drift_summary() -> dict[str, Any]:
    first = FORECAST_DAY - timedelta(days=drift.WINDOW_DAYS - 1)
    columns = [
        {
            "column": c,
            "distance": 3.0 + i / 7 if c in DRIFTED else 0.1234567 * (i + 1),
            "threshold": 2.5 + i / 11,
            "drifted": c in DRIFTED,
        }
        for i, c in enumerate(drift.DRIFT_COLUMNS)
    ]
    return {
        "version": weekly.VERSION,
        "decision": weekly.RULE,
        "run_day": FORECAST_DAY.isoformat(),
        "window": {
            "first": first.isoformat(),
            "last": FORECAST_DAY.isoformat(),
            "days": drift.WINDOW_DAYS,
            "rows": drift.WINDOW_DAYS * len(SITES),
            "min_days": drift.MIN_DAYS,
        },
        "status": "scored",
        "columns": columns,
        "drifted": list(DRIFTED),
        "flag": drift.is_flag(DRIFTED),
    }


def payloads() -> dict[str, dict[str, Any]]:
    """Each public file's path under the data folder, and its payload, checked as published."""
    records = [_record(_day(back), shift=back / 10) for back in range(HISTORY_DAYS)]
    scored = records[1:]
    scores = {r["forecast_date"]: _score(r) for r in scored}
    tracked = track_records()
    built = {
        publish.LATEST_KEY: publish.public_payload(records[0]),
        publish.HISTORY_KEY: publish.history_payload(records, scores),
        track.TRACK_KEY: track.build(
            [_score(r) for r in tracked],
            {r["forecast_date"]: r for r in tracked},
            {r["forecast_date"]: _cams(r["forecast_date"]) for r in tracked},
            climatology_table.load(),
        ),
    }
    built[weekly.PUBLIC_KEY] = weekly.public_payload(_drift_summary())
    for name, payload in built.items():
        check_public(payload, FILES[name])
    return built


def write(folder: Path) -> None:
    """Write every payload under `folder` in the bucket's byte format."""
    for name, payload in payloads().items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(encode_public(payload))

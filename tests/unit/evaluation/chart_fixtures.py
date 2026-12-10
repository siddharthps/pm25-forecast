"""Made-up data for the four charts (#80): every value invented, none read from a result.

Each `filled_*` is a chart's data file as its writer shapes it once its result exists, and each
`pending_*` the same file before. Charts 2 and 4 are dated 2025 because their schema says so,
but every number here is typed for the tests, never computed from the test year.
"""

from __future__ import annotations

import copy
from typing import Any

HEADLINE = "tcn"


def filled_models() -> dict[str, Any]:
    return {
        "panels": [
            {
                "panel": "main",
                "first_year": 2019,
                "last_year": 2024,
                "bars": [
                    {"forecaster": "ridge", "kind": "variant", "mae": 2.714},
                    {"forecaster": "tcn", "kind": "variant", "mae": 2.306},
                    {"forecaster": "persistence", "kind": "baseline", "mae": 3.456},
                    {"forecaster": "climatology", "kind": "baseline", "mae": 3.2},
                ],
                "test": {"forecaster": "tcn", "mae": 2.5},
            },
            {
                "panel": "cams_rows",
                "first_year": 2022,
                "last_year": 2024,
                "bars": [
                    {"forecaster": "ridge", "kind": "variant", "mae": 2.8},
                    {"forecaster": "tcn", "kind": "variant", "mae": 2.3},
                    {"forecaster": "cams", "kind": "baseline", "mae": 5.4},
                ],
            },
        ]
    }


def pending_models() -> dict[str, Any]:
    data = filled_models()
    data["panels"][0]["test"] = {"forecaster": None, "mae": None}
    return data


def filled_months() -> dict[str, Any]:
    months: list[dict[str, Any]] = [
        {"month": m, "rows": 300, "mae": {"tcn": 2.0 + m / 10, "persistence": 3.0 + m / 10}}
        for m in range(1, 13)
    ]
    months[1] = {"month": 2, "rows": 0, "mae": {"tcn": None, "persistence": None}}
    return {"year": 2025, "forecasters": ["tcn", "persistence"], "months": months}


def pending_months() -> dict[str, Any]:
    return {
        "year": 2025,
        "forecasters": ["tcn", "persistence"],
        "months": [
            {"month": m, "rows": None, "mae": {"tcn": None, "persistence": None}}
            for m in range(1, 13)
        ],
    }


def filled_bad_air() -> dict[str, Any]:
    return {
        "year": 2025,
        "usg_aqi": 101,
        "bad_air_days": 18,
        "bars": [
            {"forecaster": "tcn", "called": 12, "recall": 12 / 18},
            {"forecaster": "persistence", "called": 9, "recall": 0.5},
            {"forecaster": "climatology", "called": 0, "recall": 0.0},
            {"forecaster": "cams", "called": 4, "recall": 4 / 18},
        ],
    }


def pending_bad_air() -> dict[str, Any]:
    return {
        "year": 2025,
        "usg_aqi": 101,
        "bad_air_days": None,
        "bars": [
            {"forecaster": name, "called": None, "recall": None}
            for name in ("tcn", "persistence", "climatology", "cams")
        ],
    }


def filled_live() -> dict[str, Any]:
    return {
        "as_of": "2026-12-24",
        "days": [
            {
                "day": "2026-12-09",
                "method": "persistence",
                "monitors": 10,
                "forecast_mean": 8.0,
                "actual_mean": 9.25,
                "mae": 1.5,
            },
            {
                "day": "2026-12-10",
                "method": "tcn",
                "monitors": 9,
                "forecast_mean": 7.126,
                "actual_mean": 7.0,
                "mae": 0.876,
            },
            {
                "day": "2026-12-11",
                "method": "tcn",
                "monitors": 0,
                "forecast_mean": None,
                "actual_mean": None,
                "mae": None,
            },
        ],
    }


def pending_live() -> dict[str, Any]:
    return {"as_of": None, "days": []}


FILLED = {
    "chart_models.json": filled_models,
    "chart_months.json": filled_months,
    "chart_live.json": filled_live,
    "chart_bad_air.json": filled_bad_air,
}
PENDING = {
    "chart_models.json": pending_models,
    "chart_months.json": pending_months,
    "chart_live.json": pending_live,
    "chart_bad_air.json": pending_bad_air,
}


def results_json(*, test: bool, live: bool) -> dict[str, Any]:
    """The two `results.json` leaves that say whether a chart's result exists yet."""
    return {
        "headline": {"model": HEADLINE, "test_mae": 2.5 if test else None},
        "live": {"as_of": "2026-12-24" if live else None},
    }


def fresh(table: dict[str, Any], name: str) -> dict[str, Any]:
    data: dict[str, Any] = copy.deepcopy(table[name]())
    return data


def edge_months_empty() -> dict[str, Any]:
    data = filled_months()
    for month in data["months"]:
        month.update(rows=0, mae={"tcn": None, "persistence": None})
    return data


def edge_months_small() -> dict[str, Any]:
    data = filled_months()
    for month in data["months"]:
        if month["rows"]:
            month["mae"] = {"tcn": month["month"] / 20, "persistence": month["month"] / 16}
    return data


def edge_bad_air_none() -> dict[str, Any]:
    data = filled_bad_air()
    data["bad_air_days"] = 0
    for bar in data["bars"]:
        bar.update(called=0, recall=None)
    return data


def _live_day(day: str, method: str, monitors: int, k: int) -> dict[str, Any]:
    return {
        "day": day,
        "method": method,
        "monitors": monitors,
        "forecast_mean": 5.0 + (k * 7) % 9,
        "actual_mean": 4.5 + (k * 5) % 11,
        "mae": 1.0 + (k * 3) % 4,
    }


def edge_live_long() -> dict[str, Any]:
    """Thirty days with a gap, two launch runs (one of two days) and one short-staffed day."""
    days = []
    for k in range(31):
        if k == 10:
            continue
        method = "persistence" if k < 3 or k in (15, 16) else "tcn"
        days.append(_live_day(f"2026-12-{k + 1:02d}", method, 8 if k == 5 else 10, k))
    days[20] = {**days[20], "monitors": 0, "forecast_mean": None, "actual_mean": None, "mae": None}
    return {"as_of": "2026-12-31", "days": days}


def edge_live_unscored() -> dict[str, Any]:
    days = [
        {
            "day": day,
            "method": "tcn",
            "monitors": 0,
            "forecast_mean": None,
            "actual_mean": None,
            "mae": None,
        }
        for day in ("2026-12-09", "2026-12-10")
    ]
    return {"as_of": "2026-12-10", "days": days}


EDGE = {
    "months-empty": ("chart_months.json", edge_months_empty),
    "months-small": ("chart_months.json", edge_months_small),
    "bad-air-none": ("chart_bad_air.json", edge_bad_air_none),
    "live-long": ("chart_live.json", edge_live_long),
    "live-unscored": ("chart_live.json", edge_live_unscored),
}

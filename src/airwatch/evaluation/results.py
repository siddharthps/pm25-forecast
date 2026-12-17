"""Writes `results/results.json` and chart 1's data from the stored reports (#79 Part A; D-080).

`results.json` is the one source of every number in `docs/` (D-043). This module fills its
development-period values from the reports each step saved under `data/reports/` (gitignored):
the CV MAE of every variant and baseline, the two skew gaps and B's figure, the newest
validation report per source, and the newest full CAMS check (D-052: as-issued against stitched
CAMS over live days, never the test year; its 2-day timing runs are never read). Each value is
rounded to two decimals for the page (STYLE.md), and `sources` records each report's sha256,
so a number traces to an exact file and a rebuilt report shows up as a changed checksum. The
design counts come from the code that defines or enforces them (#376): the valid day's hours,
the features, the monitors, each grid, the retrain rule.

`headline.model` and `headline.reason` are D-010's choice, made by `training.selection.select`
from each variant's own CV folds (T23, D-081). The test-period values (the rest of `headline`, and
`test_vs`) are written only by T27's single test read (D-008) and the live keys by T29's snapshot
(D-044). The live keys come from the snapshot's report (`live/snapshot.json`, D-114) when it
exists, else they are null; the test-period ones are always null here. A schema refuses any key
not planned, and any planned key missing, and `write` refuses a filled test-period key without
T27's key (D-091). After the test read, `write_live` puts the live keys into the file on disk and
refuses any other change, so it copies the test values through and never creates one (D-114).

Chart 1 (D-044) is written beside it, in full precision, as two panels: the variants with
persistence and climatology on the main CV rows, and the variants again with both baselines
and CAMS on CAMS's own rows (2022 onwards, D-065; #196), so no bar is compared across row
sets. A variant's report without its CAMS-rows section is refused: rerun it.

    uv run python -m airwatch.evaluation.results    # reads data/reports/, writes results/
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any

import jsonschema
import pandas as pd

from airwatch.errors import ReportableError
from airwatch.evaluation import charts
from airwatch.evaluation.bootstrap import BLOCK_DAYS, LEVEL, RESAMPLES
from airwatch.evaluation.guard import TestRead, filled_test_keys, require_key
from airwatch.features.build import FEATURE_COLUMNS
from airwatch.logutil import configure
from airwatch.monitoring.retrain import STREAK_DAYS, WINDOW_DAYS
from airwatch.observations.aqs import MIN_HOURS
from airwatch.observations.sites import TRAINING_SITES
from airwatch.training import tuning
from airwatch.training.baselines import MAIN, WITH_CAMS
from airwatch.training.run_models import MODELS
from airwatch.training.selection import select
from airwatch.training.split import VALIDATION_YEARS
from airwatch.weather.cams_gap import FIRST_TARGET

__all__ = [
    "DECIMALS",
    "LIVE_REPORT",
    "REPORTS",
    "RESULTS_DIR",
    "Built",
    "build",
    "check",
    "design",
    "live_section",
    "main",
    "schema",
    "with_live",
    "write",
    "write_live",
]

log = logging.getLogger(__name__)

REPORTS = Path("data/reports")
RESULTS_DIR = Path("results")
DECIMALS = 2
VALIDATION_SOURCES = ("aqs", "airnow")
FORECASTERS = ("persistence", "climatology", "cams")
LIVE_REPORT = "live/snapshot.json"
PERIOD_KEYS = ("first_day", "days_scored")
GAP_KEYS = ("mae", "gap", "ci_low", "ci_high")
CAMS_GAP_REPORTS = "cams_gap/cams-gap-????-??-??.json"
GRIDS = {
    "ridge": tuning.RIDGE_GRID,
    "forest": tuning.FOREST_GRID,
    "xgboost": tuning.XGB_GRID,
    "lightgbm": tuning.LGBM_GRID,
    "lstm": tuning.LSTM_GRID,
    "tcn": tuning.TCN_GRID,
}


@dataclass(frozen=True)
class Built:
    """The contents of `results.json` and of chart 1's data file."""

    results: dict[str, Any]
    chart: dict[str, Any]


def _shown(value: float) -> float:
    """Rounded for the page; a rounded negative zero is written as 0.0."""
    return round(float(value), DECIMALS) + 0.0


class _Reader:
    """Reads reports under one root and remembers each file's sha256."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.sources: dict[str, str] = {}

    def read(self, name: str) -> dict[str, Any]:
        path = self.root / name
        if not path.is_file():
            raise ReportableError(f"report missing: {name}")
        raw = path.read_bytes()
        self.sources[name] = hashlib.sha256(raw).hexdigest()
        data: dict[str, Any] = json.loads(raw)
        return data

    def newest(self, pattern: str) -> dict[str, Any]:
        found = sorted(p.relative_to(self.root).as_posix() for p in self.root.glob(pattern))
        if not found:
            raise ReportableError(f"report missing: {pattern}")
        return self.read(found[-1])


def design() -> dict[str, Any]:
    """The design counts, each from the code that defines or enforces it (D-080)."""
    return {
        "variants": len(MODELS),
        "baselines": len(WITH_CAMS),
        "cv_folds": len(VALIDATION_YEARS),
        "ci_level": round(LEVEL * 100),
        "bootstrap_block_days": BLOCK_DAYS,
        "bootstrap_resamples": RESAMPLES,
        "valid_day_min_hours": MIN_HOURS,
        "features": len(FEATURE_COLUMNS),
        "monitors": len(TRAINING_SITES),
        "grid_settings": {name: len(GRIDS[name]) for name in MODELS},
        "retrain_window_days": WINDOW_DAYS,
        "retrain_run_days": STREAK_DAYS,
    }


def _cams_check(reader: _Reader) -> dict[str, Any]:
    """D-052's as-issued against stitched CAMS gap, from its newest full report."""
    report = reader.newest(CAMS_GAP_REPORTS)
    name = next(reversed(reader.sources))
    if report["first_day"] != FIRST_TARGET.isoformat():
        raise ReportableError(
            f"{name} starts {report['first_day']}, not {FIRST_TARGET.isoformat()} (D-052)"
        )
    return {
        "first_day": report["first_day"],
        "last_day": report["last_day"],
        "monitor_days": int(report["monitor_days"]),
        "mae_gap": _shown(report["mae_difference"]),
    }


def _years(folds: list[dict[str, Any]]) -> list[int]:
    return sorted({int(fold["fold"]) for fold in folds})


def _require_years(name: str, folds: list[dict[str, Any]], expected: Sequence[int]) -> None:
    years = _years(folds)
    if years != list(expected):
        raise ReportableError(
            f"{name} covers {years[0]} to {years[-1]}, not {expected[0]} to {expected[-1]}"
        )


def _nulls() -> dict[str, None]:
    return {"mae": None, "gap": None, "ci_low": None, "ci_high": None, "verdict": None}


def _period(period: dict[str, Any]) -> dict[str, Any]:
    return {**{k: period[k] for k in PERIOD_KEYS}, "mae": _shown(period["mae"])}


def live_section(report: dict[str, Any]) -> dict[str, Any]:
    """`results.json`'s live keys from the snapshot's report, rounded for the page."""
    return {
        "as_of": report["as_of"],
        "model": _period(report["model"]),
        "model_vs": {
            name: {
                **{k: _shown(report["model_vs"][name][k]) for k in GAP_KEYS},
                "verdict": report["model_vs"][name]["verdict"],
            }
            for name in FORECASTERS
        },
        "launch_period": _period(report["launch_period"]),
    }


def _pending_live() -> dict[str, Any]:
    return {
        "as_of": None,
        "model": {"first_day": None, "days_scored": None, "mae": None},
        "model_vs": {name: _nulls() for name in FORECASTERS},
        "launch_period": {"first_day": None, "days_scored": None, "mae": None},
    }


def build(root: Path = REPORTS) -> Built:
    """Read the reports under `root`; refuse a missing or stale one, naming it."""
    reader = _Reader(root)
    cv_years = list(VALIDATION_YEARS)
    has_live = (root / LIVE_REPORT).is_file()
    live = live_section(reader.read(LIVE_REPORT)) if has_live else _pending_live()

    baselines = reader.read("cv/baselines.json")
    _require_years("cv/baselines.json", baselines["main"]["folds"], cv_years)
    cams_years = _years(baselines["cams"]["folds"])

    variants: dict[str, dict[str, float]] = {}
    yearly: dict[str, pd.Series] = {}
    variants_on_cams: dict[str, float] = {}
    for name in MODELS:
        report = reader.read(f"cv/{name}.json")
        _require_years(f"cv/{name}.json", report["folds"], cv_years)
        if "cams_rows" not in report:
            raise ReportableError(f"cv/{name}.json has no cams_rows section: rerun it (#196)")
        on_cams = report["cams_rows"]
        _require_years(f"cv/{name}.json's cams_rows", on_cams["folds"], cams_years)
        variants_on_cams[name] = on_cams["means"][name]["mae"]
        own = [fold for fold in report["folds"] if fold["forecast"] == name]
        yearly[name] = pd.Series([f["mae"] for f in own], index=[int(f["fold"]) for f in own])
        variants[name] = {
            "mae": report["cv_mae"],
            "mae_se": report["cv_mae_se"],
            "skill": report["cv_skill"],
        }
    main_means = {name: baselines["main"]["means"][name]["mae"] for name in MAIN}
    choice = select(yearly)
    cams_means = {name: baselines["cams"]["means"][name]["mae"] for name in WITH_CAMS}

    weather = reader.read("skew/weather.json")
    airnow = reader.read("skew/airnow.json")
    validation = {
        source: reader.newest(f"validation/validation_{source}_*.json")
        for source in VALIDATION_SOURCES
    }
    cams_check = _cams_check(reader)

    out: dict[str, Any] = {
        "status": "development",
        "design": design(),
        "cv": {
            "first_year": cv_years[0],
            "last_year": cv_years[-1],
            "variants": {
                name: {key: _shown(value) for key, value in scores.items()}
                for name, scores in variants.items()
            },
            "baselines": {name: {"mae": _shown(mae)} for name, mae in main_means.items()},
            "cams_rows": {
                "first_year": cams_years[0],
                "last_year": cams_years[-1],
                "variants": {name: {"mae": _shown(mae)} for name, mae in variants_on_cams.items()},
                "baselines": {name: {"mae": _shown(mae)} for name, mae in cams_means.items()},
            },
        },
        "headline": {
            "model": choice.model,
            "reason": choice.reason,
            "test_mae": None,
            "skill_vs_persistence": None,
        },
        "test_vs": {name: _nulls() for name in FORECASTERS},
        "skew": {
            "weather_forecast_vs_observed_mae_gap": _shown(
                weather["weather_forecast_vs_observed_mae_gap"]["mean"]
            ),
            "forecast_trained_vs_main_mae_gap": _shown(
                weather["forecast_trained_vs_main_mae_gap"]["mean"]
            ),
            "airnow_vs_aqs_mae_gap": _shown(airnow["airnow_vs_aqs_mae_gap"]),
        },
        "cams_check": cams_check,
        "validation": {
            source: {
                "rows_in": int(report["rows_in"]),
                "rows_kept": int(report["rows_kept"]),
                "rows_excluded": int(report["rows_in"]) - int(report["rows_kept"]),
            }
            for source, report in validation.items()
        },
        "live": live,
        "sources": dict(sorted(reader.sources.items())),
    }
    chart = {
        "panels": [
            {
                "panel": "main",
                "first_year": cv_years[0],
                "last_year": cv_years[-1],
                "bars": [
                    *(
                        {"forecaster": n, "kind": "variant", "mae": s["mae"]}
                        for n, s in variants.items()
                    ),
                    *(
                        {"forecaster": n, "kind": "baseline", "mae": m}
                        for n, m in main_means.items()
                    ),
                ],
                "test": {"forecaster": None, "mae": None},
            },
            {
                "panel": "cams_rows",
                "first_year": cams_years[0],
                "last_year": cams_years[-1],
                "bars": [
                    *(
                        {"forecaster": n, "kind": "variant", "mae": m}
                        for n, m in variants_on_cams.items()
                    ),
                    *(
                        {"forecaster": n, "kind": "baseline", "mae": m}
                        for n, m in cams_means.items()
                    ),
                ],
            },
        ]
    }
    return Built(results=out, chart=chart)


def schema() -> dict[str, Any]:
    """The schema every key of `results.json` must fit; nothing else is allowed."""
    text = resources.files("airwatch.evaluation").joinpath("schemas/results.schema.json")
    loaded: dict[str, Any] = json.loads(text.read_text(encoding="utf-8"))
    return loaded


def check(results: dict[str, Any]) -> None:
    """Raise ReportableError naming where `results` leaves the schema."""
    validator = jsonschema.Draft202012Validator(schema())
    errors = list(validator.iter_errors(results))
    if errors:
        top = max(errors, key=jsonschema.exceptions.relevance)
        where = "/".join(str(part) for part in top.absolute_path) or "the top level"
        raise ReportableError(f"results.json schema: refused at {where}")


def _text(data: dict[str, Any]) -> bytes:
    return (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def write(built: Built, out_dir: Path = RESULTS_DIR, *, key: TestRead | None = None) -> list[Path]:
    """Check, then write `results.json` and `chart_models.json` into `out_dir`."""
    require_key("results.json", filled_test_keys(built.results), key)
    check(built.results)
    charts.check("chart_models.json", built.chart)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = [out_dir / "results.json", out_dir / "chart_models.json"]
    for path, data in zip(paths, (built.results, built.chart), strict=True):
        path.write_bytes(_text(data))
    return paths


def with_live(results: dict[str, Any], root: Path = REPORTS) -> dict[str, Any]:
    """A copy of `results` with the live keys from the snapshot's report and its sha256."""
    reader = _Reader(root)
    live = live_section(reader.read(LIVE_REPORT))
    sources = dict(sorted({**results["sources"], **reader.sources}.items()))
    return {**results, "live": live, "sources": sources}


def _outside_live(results: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in results.items() if k != "live"}
    if isinstance(out.get("sources"), dict):
        out["sources"] = {k: v for k, v in out["sources"].items() if k != LIVE_REPORT}
    return out


def write_live(results: dict[str, Any], out_dir: Path = RESULTS_DIR) -> Path:
    """Write `results` over `out_dir/results.json` if it changes only the live keys (D-114)."""
    path = out_dir / "results.json"
    if not path.is_file():
        raise ReportableError("results.json missing: run the results first")
    disk = _outside_live(json.loads(path.read_bytes()))
    new = _outside_live(results)
    changed = sorted(
        k for k in disk.keys() | new.keys() if k not in disk or k not in new or disk[k] != new[k]
    )
    if changed:
        raise ReportableError(
            f"results.json: the live write would change {', '.join(changed)} (D-114)"
        )
    check(results)
    path.write_bytes(_text(results))
    return path


def main() -> int:
    configure()
    try:
        paths = write(build())
    except ReportableError as exc:
        log.error("results not written: %s", exc)
        return 1
    log.info("wrote %s", ", ".join(p.as_posix() for p in paths))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

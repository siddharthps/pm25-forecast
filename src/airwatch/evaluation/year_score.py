"""One year scored the way T27 scores 2025 (#33; D-009, D-045, D-065, D-092, D-106, D-112).

Pure: rows in, scores out, nothing read or written. `score_year` takes the year's rows (label,
D-1 mean, CAMS mean), the headline's forecast for them and the training rows, and scores as CV
does (`training.cv`):

- **the exam rows:** a label and a D-1 mean. A site-day without a label is counted, never
  scored or filled (D-106); the headline, persistence and climatology are scored there.
- **CAMS's rows:** the exam rows that also have a CAMS mean, where the headline and CAMS are
  scored again, so no two forecasters are compared on different rows (D-065).
- **Climatology** is built from the training rows only, which must end at the gap day before
  the year (`split.outer_fold`), as CV's fold for that year.
- **Each baseline against the headline:** D-045's interval and verdict on its own rows.

`fill` writes the scores into `results.json`'s test keys and charts 1, 2 and 4 (chart 4 on
CAMS's rows, where none of the four is blank, D-092); it takes 2025 only, with T27's key.
`against_cv` lines a known year's scores up with CV's reports for that fold: the proof that
this code reproduces CV's numbers before it scores 2025 (D-112).
"""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from airwatch.errors import ReportableError
from airwatch.evaluation import charts
from airwatch.evaluation.bootstrap import RESAMPLES, GapInterval, mae_gap_interval
from airwatch.evaluation.guard import TestRead, require_key
from airwatch.evaluation.results import DECIMALS, Built
from airwatch.observations.metadata import TEST_YEAR
from airwatch.training.baselines import climatology
from airwatch.training.cv import MissingForecastError, exam_mask, score
from airwatch.training.run_models import MODELS
from airwatch.training.split import VALIDATION_YEARS, outer_fold

__all__ = [
    "MATCH_TOLERANCE",
    "Check",
    "YearScore",
    "against_cv",
    "fill",
    "score_year",
]

MATCH_TOLERANCE = 1e-9
BASELINES = ("persistence", "climatology", "cams")
ON_CAMS = "cams_rows"


@dataclass(frozen=True)
class YearScore:
    """A year's exam rows with every forecast, their scores, and each baseline's interval."""

    year: int
    headline: str
    main: pd.DataFrame
    on_cams: pd.DataFrame
    unlabelled: int
    no_d1: int
    scores: Mapping[str, Mapping[str, dict[str, Any]]]
    vs: Mapping[str, GapInterval]


@dataclass(frozen=True)
class Check:
    """One of the proof's numbers beside CV's for the same fold, forecaster and rows."""

    forecaster: str
    rows: str
    n: int
    cv_n: int
    mae: float
    cv_mae: float
    same: bool


def _refuse(message: str) -> ReportableError:
    return ReportableError(f"year_score: {message}")


def _days(values: pd.Series) -> pd.Series:
    return pd.Series(pd.to_datetime(values).dt.date, index=values.index)


def _blank(name: str, values: pd.Series, year: int) -> None:
    blank = int(values.isna().sum())
    if blank:
        raise MissingForecastError(f"forecast_missing: {name}, {year}, {blank} row(s) blank")


def _require_rows(table: pd.DataFrame, train: pd.DataFrame, headline: str, year: int) -> None:
    if headline not in MODELS:
        raise _refuse(f"{headline} is not a variant")
    days = _days(table["target_day"])
    outside = int((pd.to_datetime(days).dt.year != year).sum())
    if outside:
        raise _refuse(f"{outside} rows outside {year}")
    gap_day = outer_fold(year).train_last
    late = int((_days(train["target_day"]) > gap_day).sum())
    if late:
        raise _refuse(f"{late} training rows after {gap_day}, the gap day")


def _interval(
    rows: pd.DataFrame, baseline: str, headline: str, resamples: int, key: TestRead | None
) -> GapInterval:
    y = rows["label"].to_numpy(float)
    return mae_gap_interval(
        list(_days(rows["target_day"])),
        rows[baseline].to_numpy(float) - y,
        rows[headline].to_numpy(float) - y,
        resamples=resamples,
        key=key,
    )


def _scores(rows: pd.DataFrame, names: tuple[str, ...]) -> dict[str, dict[str, Any]]:
    y = rows["label"].to_numpy(float)
    base = rows["persistence"].to_numpy(float)
    return {name: score(y, rows[name].to_numpy(float), base) for name in names}


def score_year(  # noqa: PLR0913  (the rows, the headline's forecast, D-045's count, and the key)
    table: pd.DataFrame,
    train: pd.DataFrame,
    headline: str,
    forecast: pd.Series,
    *,
    year: int,
    resamples: int = RESAMPLES,
    key: TestRead | None = None,
) -> YearScore:
    """Score `headline`'s `forecast` and the three baselines on `table`'s rows of `year`."""
    in_test = int((pd.to_datetime(_days(table["target_day"])).dt.year == TEST_YEAR).sum())
    require_key("year_score", in_test, key)
    _require_rows(table, train, headline, year)
    if not forecast.index.equals(table.index):
        raise _refuse("the forecast's rows differ from the table's")
    exam = exam_mask(table)
    main = table.loc[exam, ["site_id", "target_day", "label", "cams_mean"]].copy()
    main[headline] = forecast[exam].astype(float)
    main["persistence"] = table.loc[exam, "pm_mean_d1"].astype(float)
    main["climatology"] = climatology(train[train["label"].notna()], main)
    _blank(headline, main[headline], year)
    _blank("climatology", main["climatology"], year)
    main = main.rename(columns={"cams_mean": "cams"}).reset_index(drop=True)
    on_cams = main[main["cams"].notna()].reset_index(drop=True)
    main = main.drop(columns="cams")
    with_label = table["label"].notna()
    return YearScore(
        year=year,
        headline=headline,
        main=main,
        on_cams=on_cams,
        unlabelled=int((~with_label).sum()),
        no_d1=int((with_label & table["pm_mean_d1"].isna()).sum()),
        scores={
            "main": _scores(main, (headline, "persistence", "climatology")),
            ON_CAMS: _scores(on_cams, (headline, "persistence", "cams")),
        },
        vs={
            "persistence": _interval(main, "persistence", headline, resamples, key),
            "climatology": _interval(main, "climatology", headline, resamples, key),
            "cams": _interval(on_cams, "cams", headline, resamples, key),
        },
    )


def _shown(value: float) -> float:
    return round(float(value), DECIMALS) + 0.0


def fill(
    built: Built, scored: YearScore, *, key: TestRead | None
) -> tuple[Built, dict[str, dict[str, Any]]]:
    """A copy of `built` with the test keys filled, and charts 2 and 4's data."""
    if scored.year != TEST_YEAR:
        raise _refuse(f"results.json takes {TEST_YEAR} only, not {scored.year}")
    require_key("year_score", len(scored.main), key)
    out = copy.deepcopy(built)
    h = scored.headline
    main = scored.scores["main"]
    out.results["headline"]["test_mae"] = _shown(main[h]["mae"])
    out.results["headline"]["skill_vs_persistence"] = _shown(main[h]["skill"])
    for name in BASELINES:
        part = ON_CAMS if name == "cams" else "main"
        gap = scored.vs[name]
        out.results["test_vs"][name] = {
            "mae": _shown(scored.scores[part][name]["mae"]),
            "gap": _shown(gap.gap),
            "ci_low": _shown(gap.low),
            "ci_high": _shown(gap.high),
            "verdict": gap.verdict,
        }
    out.chart["panels"][0]["test"] = {"forecaster": h, "mae": float(main[h]["mae"])}
    chart_files = {
        "chart_months.json": charts.months(scored.main, h, key=key),
        "chart_bad_air.json": charts.bad_air(scored.on_cams, h, key=key),
    }
    return out, chart_files


def _fold(folds: list[dict[str, Any]], *, name: str, file: str, year: int) -> dict[str, Any]:
    for row in folds:
        if row["forecast"] == name and int(row["fold"]) == year:
            return row
    raise _refuse(f"no {year} fold for {name} in cv/{file}")


def against_cv(scored: YearScore, reports: Path) -> list[Check]:
    """Each of `scored`'s numbers beside CV's report for the same fold (a CV year only)."""
    year, h = scored.year, scored.headline
    if year not in VALIDATION_YEARS:
        first, last = VALIDATION_YEARS[0], VALIDATION_YEARS[-1]
        raise _refuse(f"CV has no {year} fold: the proof runs on {first} to {last}")
    cv = reports / "cv"
    baselines = json.loads((cv / "baselines.json").read_text(encoding="utf-8"))
    model = json.loads((cv / f"{h}.json").read_text(encoding="utf-8"))
    wanted = [
        (h, "main", model["folds"], f"{h}.json"),
        ("persistence", "main", baselines["main"]["folds"], "baselines.json"),
        ("climatology", "main", baselines["main"]["folds"], "baselines.json"),
        (h, ON_CAMS, model["cams_rows"]["folds"], f"{h}.json"),
        ("cams", ON_CAMS, baselines["cams"]["folds"], "baselines.json"),
    ]
    checks = []
    for name, part, folds, file in wanted:
        row = _fold(folds, name=name, file=file, year=year)
        got = scored.scores[part][name]
        n, mae = int(got["n"]), float(got["mae"])
        cv_n, cv_mae = int(row["n"]), float(row["mae"])
        same = n == cv_n and abs(mae - cv_mae) <= MATCH_TOLERANCE
        checks.append(Check(name, part, n, cv_n, mae, cv_mae, same=same))
    return checks

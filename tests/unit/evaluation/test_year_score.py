"""One year scored as T27 scores 2025 (#33; D-009, D-045, D-065, D-092, D-106, D-112).

On made-up rows: the headline, persistence and climatology on the exam rows (a label and a D-1
mean, as CV), the headline and CAMS again on the exam rows that also have a CAMS mean; a site-day
without a label is counted, never scored (D-106). Each baseline gets D-045's interval and
verdict. The climatology is built only from the training rows, which must end at the gap day
before the year. `fill` puts the scores into `results.json`'s test keys and charts 1, 2 and 4
(chart 4 on CAMS's rows, where no forecaster is blank, D-092), and `against_cv` lines a known
year's scores up with CV's reports for the proof on 2024.
"""

from __future__ import annotations

import copy
import json
import math
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from airwatch.errors import ReportableError
from airwatch.evaluation import results
from airwatch.evaluation.bootstrap import mae_gap_interval
from airwatch.evaluation.guard import TestPeriodError, TestRead
from airwatch.evaluation.year_score import (
    Check,
    YearScore,
    _shown,
    against_cv,
    fill,
    score_year,
)
from airwatch.training.cv import MissingForecastError, score
from tests.unit.evaluation.test_results import make_reports

SITES = ("04-013-0001", "04-013-0002")
RESAMPLES = 200


def _table(year: int, days: int = 10) -> tuple[pd.DataFrame, pd.Series, pd.DataFrame]:
    """Rows of `year` from 1 March, two monitors; the headline is off by 0.5, persistence by 1,
    CAMS by 2 from the fifth day; one row has no D-1 mean and one no label."""
    first = date(year, 3, 1)
    rows = []
    for k in range(days):
        day = first + timedelta(days=k)
        for s, site in enumerate(SITES):
            label = 10.0 + k if s == 0 else 20.0
            rows.append(
                {
                    "site_id": site,
                    "target_day": day,
                    "label": label,
                    "pm_mean_d1": label + 1.0,
                    "cams_mean": label + 2.0 if k >= 4 else np.nan,
                }
            )
    table = pd.DataFrame(rows)
    table.loc[3, "pm_mean_d1"] = np.nan
    table.loc[6, "label"] = np.nan
    forecast = table["label"].fillna(15.0) + 0.5
    train_days = pd.date_range(date(year - 1, 1, 1), date(year - 1, 12, 30)).date
    train = pd.DataFrame(
        [
            {"site_id": site, "target_day": d, "label": 10.0 if s == 0 else 20.0}
            for d in train_days
            for s, site in enumerate(SITES)
        ]
    )
    return table, forecast, train


def _scored(year: int = 2024, **kwargs: Any) -> YearScore:
    table, forecast, train = _table(year)
    return score_year(table, train, "tcn", forecast, year=year, resamples=RESAMPLES, **kwargs)


def test_the_exam_rows_are_cvs_and_unlabelled_site_days_are_counted() -> None:
    got = _scored()
    assert len(got.main) == 18
    assert got.unlabelled == 1
    assert got.no_d1 == 1
    assert len(got.on_cams) == 12
    assert got.on_cams["cams"].notna().all()


def test_the_scores_match_a_hand_computed_answer() -> None:
    got = _scored()
    main, on_cams = got.scores["main"], got.scores["cams_rows"]
    assert main["tcn"]["mae"] == pytest.approx(0.5, abs=1e-12)
    assert main["persistence"]["mae"] == pytest.approx(1.0, abs=1e-12)
    assert main["tcn"]["skill"] == pytest.approx(0.5, abs=1e-12)
    y = got.main["label"].to_numpy(float)
    climatology = np.where(got.main["site_id"] == SITES[0], 10.0, 20.0)
    assert main["climatology"]["mae"] == pytest.approx(np.mean(np.abs(climatology - y)))
    assert on_cams["cams"]["mae"] == pytest.approx(2.0, abs=1e-12)
    assert on_cams["tcn"]["mae"] == pytest.approx(0.5, abs=1e-12)
    assert on_cams["tcn"]["n"] == on_cams["cams"]["n"] == 12


def test_the_scores_are_cv_scores_own() -> None:
    got = _scored()
    y = got.main["label"].to_numpy(float)
    base = got.main["persistence"].to_numpy(float)
    for name in ("tcn", "persistence", "climatology"):
        expected = score(y, got.main[name].to_numpy(float), base)
        assert pd.Series(got.scores["main"][name]).equals(pd.Series(expected))


def test_each_baseline_gets_d045s_interval_on_its_own_rows() -> None:
    got = _scored()
    persistence, cams = got.vs["persistence"], got.vs["cams"]
    assert (persistence.gap, persistence.low, persistence.high) == pytest.approx((0.5, 0.5, 0.5))
    assert persistence.verdict == "better"
    assert (cams.gap, cams.low, cams.high) == pytest.approx((1.5, 1.5, 1.5))
    climatology = got.vs["climatology"]
    expected = got.scores["main"]["climatology"]["mae"] - got.scores["main"]["tcn"]["mae"]
    assert climatology.gap == pytest.approx(expected, abs=1e-12)
    assert climatology.low <= climatology.gap <= climatology.high


def test_the_interval_repeats_exactly() -> None:
    assert _scored().vs == _scored().vs


def test_climatology_reads_only_the_training_rows() -> None:
    table, forecast, train = _table(2024)
    changed = table.assign(label=table["label"] * 3)
    a = score_year(table, train, "tcn", forecast, year=2024, resamples=RESAMPLES)
    b = score_year(changed, train, "tcn", forecast, year=2024, resamples=RESAMPLES)
    assert a.main["climatology"].tolist() == b.main["climatology"].tolist()
    warmer = train.assign(label=train["label"] + 1.0)
    c = score_year(table, warmer, "tcn", forecast, year=2024, resamples=RESAMPLES)
    assert (c.main["climatology"] - a.main["climatology"]).tolist() == [1.0] * len(a.main)


def test_a_training_row_past_the_gap_day_is_refused() -> None:
    table, forecast, train = _table(2024)
    late = pd.DataFrame([{"site_id": SITES[0], "target_day": date(2023, 12, 31), "label": 1.0}])
    with pytest.raises(
        ReportableError, match=r"^year_score: 1 training rows after 2023-12-30, the gap day$"
    ):
        score_year(table, pd.concat([train, late]), "tcn", forecast, year=2024)


def test_a_row_outside_the_year_is_refused() -> None:
    table, forecast, train = _table(2024)
    table.loc[0, "target_day"] = date(2023, 12, 31)
    with pytest.raises(ReportableError, match=r"^year_score: 1 rows outside 2024$"):
        score_year(table, train, "tcn", forecast, year=2024)


def test_a_blank_headline_forecast_on_an_exam_row_is_refused() -> None:
    table, forecast, train = _table(2024)
    forecast.iloc[0] = np.nan
    with pytest.raises(
        MissingForecastError, match=r"^forecast_missing: tcn, 2024, 1 row\(s\) blank$"
    ):
        score_year(table, train, "tcn", forecast, year=2024)


def test_a_blank_headline_forecast_off_the_exam_rows_is_fine() -> None:
    table, forecast, train = _table(2024)
    forecast.iloc[3] = np.nan
    assert len(score_year(table, train, "tcn", forecast, year=2024, resamples=20).main) == 18


def test_a_forecast_on_another_index_is_refused() -> None:
    table, forecast, train = _table(2024)
    with pytest.raises(ReportableError, match=r"^year_score: the forecast's rows differ"):
        score_year(table, train, "tcn", forecast.iloc[1:], year=2024)


def test_the_headline_must_be_a_variant() -> None:
    table, forecast, train = _table(2024)
    with pytest.raises(ReportableError, match=r"^year_score: cams is not a variant$"):
        score_year(table, train, "cams", forecast, year=2024)


def test_the_test_year_needs_t27s_key() -> None:
    with pytest.raises(TestPeriodError, match=r"^year_score: 20 in the test period,"):
        _scored(2025)
    assert len(_scored(2025, key=TestRead()).main) == 18


def _built(tmp_path: Path) -> results.Built:
    return results.build(make_reports(tmp_path / "reports"))


def test_fill_writes_the_test_keys_at_two_decimals(tmp_path: Path) -> None:
    got = _scored(2025, key=TestRead())
    built, chart_files = fill(_built(tmp_path), got, key=TestRead())
    r = built.results
    assert r["headline"]["test_mae"] == 0.5
    assert r["headline"]["skill_vs_persistence"] == 0.5
    assert r["test_vs"]["persistence"] == {
        "mae": 1.0,
        "gap": 0.5,
        "ci_low": 0.5,
        "ci_high": 0.5,
        "verdict": "better",
    }
    assert r["test_vs"]["cams"]["mae"] == 2.0
    clim = got.scores["main"]["climatology"]["mae"]
    assert r["test_vs"]["climatology"]["mae"] == round(clim, 2)
    assert built.chart["panels"][0]["test"] == {"forecaster": "tcn", "mae": 0.5}
    assert set(chart_files) == {"chart_months.json", "chart_bad_air.json"}
    assert chart_files["chart_months.json"]["months"][2]["rows"] == 18
    bars = {b["forecaster"]: b for b in chart_files["chart_bad_air.json"]["bars"]}
    assert set(bars) == {"tcn", "persistence", "climatology", "cams"}


def test_fill_leaves_the_built_reports_unchanged(tmp_path: Path) -> None:
    built = _built(tmp_path)
    before = copy.deepcopy(built)
    fill(built, _scored(2025, key=TestRead()), key=TestRead())
    assert built == before


def test_filled_results_fit_the_schema_and_write_only_with_the_key(tmp_path: Path) -> None:
    built, _ = fill(_built(tmp_path), _scored(2025, key=TestRead()), key=TestRead())
    with pytest.raises(TestPeriodError, match=r"^results\.json: 17 in the test period,"):
        results.write(built, tmp_path / "out")
    assert not (tmp_path / "out").exists()
    results.write(built, tmp_path / "out", key=TestRead())
    written = json.loads((tmp_path / "out" / "results.json").read_text(encoding="utf-8"))
    assert written["test_vs"]["cams"]["verdict"] == "better"


def test_fill_refuses_a_known_year(tmp_path: Path) -> None:
    with pytest.raises(
        ReportableError, match=r"^year_score: results\.json takes 2025 only, not 2024$"
    ):
        fill(_built(tmp_path), _scored(2024), key=TestRead())


def test_the_schema_refuses_a_half_filled_comparison(tmp_path: Path) -> None:
    built, _ = fill(_built(tmp_path), _scored(2025, key=TestRead()), key=TestRead())
    built.results["test_vs"]["climatology"]["verdict"] = None
    with pytest.raises(
        ReportableError, match=r"^results\.json schema: refused at test_vs/climatology$"
    ):
        results.check(built.results)


def test_the_schema_refuses_a_live_comparison_filled_alone(tmp_path: Path) -> None:
    """T27 widens the test keys only; the live keys are filled whole by the snapshot (D-114)."""
    built = _built(tmp_path)
    built.results["live"]["model_vs"]["cams"]["mae"] = 1.0
    with pytest.raises(ReportableError, match=r"^results\.json schema: refused at live$"):
        results.check(built.results)


def _cv_reports(root: Path, got: YearScore, *, nudge: float = 0.0) -> Path:
    """CV's reports as `run_cv` and `run_models` lay them out, with `got`'s numbers for 2024."""
    cv = root / "cv"
    cv.mkdir(parents=True)

    def fold(name: str, part: str) -> dict[str, Any]:
        s = got.scores[part][name]
        return {"fold": 2024, "forecast": name, "n": s["n"], "mae": s["mae"] + nudge}

    other = {"fold": 2023, "forecast": "persistence", "n": 5, "mae": 9.0}
    baselines = {
        "main": {"folds": [other, fold("persistence", "main"), fold("climatology", "main")]},
        "cams": {"folds": [fold("persistence", "cams_rows"), fold("cams", "cams_rows")]},
    }
    tcn = {
        "folds": [fold("tcn", "main"), fold("persistence", "main")],
        "cams_rows": {"folds": [fold("tcn", "cams_rows"), fold("cams", "cams_rows")]},
    }
    (cv / "baselines.json").write_text(json.dumps(baselines), encoding="utf-8")
    (cv / "tcn.json").write_text(json.dumps(tcn), encoding="utf-8")
    return root


def test_against_cv_lines_up_each_number_with_its_report(tmp_path: Path) -> None:
    got = _scored()
    checks = against_cv(got, _cv_reports(tmp_path, got))
    assert [(c.forecaster, c.rows) for c in checks] == [
        ("tcn", "main"),
        ("persistence", "main"),
        ("climatology", "main"),
        ("tcn", "cams_rows"),
        ("cams", "cams_rows"),
    ]
    assert all(c.same for c in checks)
    assert checks[0] == Check(
        "tcn", "main", 18, 18, 0.5, got.scores["main"]["tcn"]["mae"], same=True
    )


def test_against_cv_flags_a_gap_past_a_billionth(tmp_path: Path) -> None:
    got = _scored()
    checks = against_cv(got, _cv_reports(tmp_path, got, nudge=2e-9))
    assert not any(c.same for c in checks)
    close = against_cv(got, _cv_reports(tmp_path / "b", got, nudge=5e-10))
    assert all(c.same for c in close)


def test_against_cv_flags_a_different_row_count(tmp_path: Path) -> None:
    got = _scored()
    root = _cv_reports(tmp_path, got)
    path = root / "cv" / "tcn.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    report["folds"][0]["n"] = 17
    path.write_text(json.dumps(report), encoding="utf-8")
    assert [c.same for c in against_cv(got, root)] == [False, True, True, True, True]


def test_against_cv_refuses_a_missing_fold(tmp_path: Path) -> None:
    got = _scored()
    root = _cv_reports(tmp_path, got)
    path = root / "cv" / "baselines.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    report["cams"]["folds"] = report["cams"]["folds"][:1]
    path.write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(
        ReportableError, match=r"^year_score: no 2024 fold for cams in cv/baselines\.json$"
    ):
        against_cv(got, root)


def test_against_cv_refuses_the_test_year() -> None:
    with pytest.raises(ReportableError, match=r"^year_score: CV has no 2025 fold"):
        against_cv(_scored(2025, key=TestRead()), Path("unused"))


def test_the_interval_takes_the_resample_count_given() -> None:
    table, forecast, train = _table(2024)
    got = score_year(table, train, "tcn", forecast, year=2024, resamples=300)
    y = got.main["label"].to_numpy(float)
    expected = mae_gap_interval(
        list(got.main["target_day"]),
        got.main["climatology"].to_numpy(float) - y,
        got.main["tcn"].to_numpy(float) - y,
        resamples=300,
    )
    assert got.vs["climatology"] == expected


def test_a_blank_climatology_on_an_exam_row_is_refused() -> None:
    table, forecast, train = _table(2024)
    one_monitor = train[train["site_id"] == SITES[0]]
    with pytest.raises(
        MissingForecastError, match=r"^forecast_missing: climatology, 2024, 9 row\(s\) blank$"
    ):
        score_year(table, one_monitor, "tcn", forecast, year=2024, resamples=RESAMPLES)


def test_a_value_rounding_to_minus_zero_is_shown_as_zero() -> None:
    shown = _shown(-0.001)
    assert shown == 0.0
    assert math.copysign(1.0, shown) == 1.0

"""The results.json writer, development-period values (#79 Part A; D-043, D-044, D-080).

Made-up reports in a temporary folder stand in for `data/reports/`. The written file must match
a hand-built expected file, every value rounded to two decimals and traced to its source's
sha256; the schema refuses any key not planned; the headline model is D-010's choice from the
variants' own folds (D-081) while the test-period and live keys stay null whatever the reports
hold; and a stale or missing report is refused, saying which.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import jsonschema
import pandas as pd
import pytest

from airwatch.errors import ReportableError
from airwatch.evaluation import results
from airwatch.evaluation.bootstrap import BLOCK_DAYS, RESAMPLES
from airwatch.features.build import FEATURE_COLUMNS
from airwatch.monitoring.retrain import STREAK_DAYS, WINDOW_DAYS
from airwatch.observations.aqs import MIN_HOURS
from airwatch.observations.sites import TRAINING_SITES
from airwatch.training import tuning
from airwatch.training.run_models import MODELS
from airwatch.training.selection import SIMPLICITY

YEARS = [2019, 2020, 2021, 2022, 2023, 2024]
CAMS_YEARS = [2022, 2023, 2024]
CAMS_ROWS_MAE = {
    "ridge": 2.9,
    "forest": 2.814,
    "xgboost": 2.7,
    "lightgbm": 2.71,
    "lstm": 2.6,
    "tcn": 2.605,
}
MODEL_MAE = {
    "ridge": 2.714,
    "forest": 2.655,
    "xgboost": 2.6149,
    "lightgbm": 2.625,
    "lstm": 2.7,
    "tcn": 2.71,
}


def _folds(
    years: list[int], forecasts: list[str], mae: dict[str, list[float]] | None = None
) -> list[dict[str, Any]]:
    by = mae or {}
    return [
        {"fold": y, "forecast": f, "mae": by[f][k] if f in by else 1.0}
        for k, y in enumerate(years)
        for f in forecasts
    ]


def _means(maes: dict[str, float]) -> dict[str, dict[str, float]]:
    return {name: {"mae": mae} for name, mae in maes.items()}


def make_reports(
    root: Path, *, model_years: list[int] = YEARS, yearly: dict[str, list[float]] | None = None
) -> Path:
    cv = root / "cv"
    cv.mkdir(parents=True)
    baselines = {
        "main": {
            "folds": _folds(YEARS, ["persistence", "climatology"]),
            "means": _means({"persistence": 3.456, "climatology": 4.004}),
        },
        "cams": {
            "folds": _folds(CAMS_YEARS, ["persistence", "climatology", "cams"]),
            "means": _means({"persistence": 3.215, "climatology": 3.987, "cams": 4.444}),
        },
    }
    (cv / "baselines.json").write_text(json.dumps(baselines), encoding="utf-8")
    for k, name in enumerate(MODELS):
        report = {
            "model": name,
            "folds": _folds(
                model_years,
                [name, "persistence"],
                {name: (yearly or {}).get(name, [MODEL_MAE[name]] * len(model_years))},
            ),
            "cv_mae": MODEL_MAE[name],
            "cv_mae_se": 0.1 + k / 100,
            "cv_skill": 0.2 + k / 100,
            "cams_rows": {
                "folds": _folds(CAMS_YEARS, [name, "persistence", "cams"]),
                "means": _means({name: CAMS_ROWS_MAE[name], "persistence": 3.215, "cams": 4.444}),
            },
        }
        (cv / f"{name}.json").write_text(json.dumps(report), encoding="utf-8")
    skew = root / "skew"
    skew.mkdir()
    weather = {
        "weather_forecast_vs_observed_mae_gap": {"mean": 0.125, "se": 0.5},
        "forecast_trained_vs_main_mae_gap": {"mean": -0.0049, "se": 0.25},
    }
    (skew / "weather.json").write_text(json.dumps(weather), encoding="utf-8")
    (skew / "airnow.json").write_text(
        json.dumps({"airnow_vs_aqs_mae_gap": 0.062}), encoding="utf-8"
    )
    validation = root / "validation"
    validation.mkdir()
    for source, (old_in, new_in) in {"aqs": (10, 1000), "airnow": (20, 500)}.items():
        for stamp, rows_in in (("20261120T005556Z", old_in), ("20261124T163841Z", new_in)):
            report = {"source": source, "rows_in": rows_in, "rows_kept": rows_in - 7}
            path = validation / f"validation_{source}_{stamp}.json"
            path.write_text(json.dumps(report), encoding="utf-8")
    cams_gap = root / "cams_gap"
    cams_gap.mkdir()
    (cams_gap / "cams-gap-2026-11-24.json").write_text(json.dumps(CAMS_GAP), encoding="utf-8")
    timing = {**CAMS_GAP, "last_day": "2026-04-04", "monitor_days": 19, "mae_difference": 9.9}
    (cams_gap / "cams-gap-2026-11-24-first2.json").write_text(json.dumps(timing), encoding="utf-8")
    return root


CAMS_GAP = {
    "monitor_days": 2271,
    "first_day": "2026-04-03",
    "last_day": "2026-11-22",
    "mae_as_issued": 6.159,
    "mae_stitched": 5.607,
    "mae_difference": 0.5521,
}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def expected(root: Path) -> dict[str, Any]:
    nulls = {"mae": None, "gap": None, "ci_low": None, "ci_high": None, "verdict": None}
    files = [
        "cams_gap/cams-gap-2026-11-24.json",
        "cv/baselines.json",
        *(f"cv/{name}.json" for name in MODELS),
        "skew/airnow.json",
        "skew/weather.json",
        "validation/validation_airnow_20261124T163841Z.json",
        "validation/validation_aqs_20261124T163841Z.json",
    ]
    return {
        "status": "development",
        "design": {
            "variants": 6,
            "baselines": 3,
            "cv_folds": 6,
            "ci_level": 95,
            "bootstrap_block_days": 7,
            "bootstrap_resamples": 10000,
            "valid_day_min_hours": 18,
            "features": 21,
            "monitors": 10,
            "grid_settings": {
                "ridge": 13,
                "forest": 20,
                "xgboost": 27,
                "lightgbm": 27,
                "lstm": 9,
                "tcn": 9,
            },
            "retrain_window_days": 30,
            "retrain_run_days": 14,
        },
        "cams_check": {
            "first_day": "2026-04-03",
            "last_day": "2026-11-22",
            "monitor_days": 2271,
            "mae_gap": 0.55,
        },
        "cv": {
            "first_year": 2019,
            "last_year": 2024,
            "variants": {
                name: {
                    "mae": round(MODEL_MAE[name], 2),
                    "mae_se": round(0.1 + k / 100, 2),
                    "skill": round(0.2 + k / 100, 2),
                }
                for k, name in enumerate(MODELS)
            },
            "baselines": {"persistence": {"mae": 3.46}, "climatology": {"mae": 4.0}},
            "cams_rows": {
                "first_year": 2022,
                "last_year": 2024,
                "variants": {name: {"mae": round(CAMS_ROWS_MAE[name], 2)} for name in MODELS},
                "baselines": {
                    "persistence": {"mae": 3.21},
                    "climatology": {"mae": 3.99},
                    "cams": {"mae": 4.44},
                },
            },
        },
        "headline": {
            "model": "xgboost",
            "reason": "lowest mean CV MAE",
            "test_mae": None,
            "skill_vs_persistence": None,
        },
        "test_vs": {name: dict(nulls) for name in ("persistence", "climatology", "cams")},
        "skew": {
            "weather_forecast_vs_observed_mae_gap": 0.12,
            "forecast_trained_vs_main_mae_gap": 0.0,
            "airnow_vs_aqs_mae_gap": 0.06,
        },
        "validation": {
            "aqs": {"rows_in": 1000, "rows_kept": 993, "rows_excluded": 7},
            "airnow": {"rows_in": 500, "rows_kept": 493, "rows_excluded": 7},
        },
        "live": {
            "as_of": None,
            "model": {"first_day": None, "days_scored": None, "mae": None},
            "model_vs": {name: dict(nulls) for name in ("persistence", "climatology", "cams")},
            "launch_period": {"first_day": None, "days_scored": None, "mae": None},
        },
        "sources": {name: _sha(root / name) for name in files},
    }


def test_the_written_file_is_the_expected_one(tmp_path: Path) -> None:
    root = make_reports(tmp_path / "reports")
    paths = results.write(results.build(root), tmp_path / "out")
    written = json.loads(paths[0].read_bytes())
    assert written == expected(root)
    assert json.dumps(written["skew"]).count("-0.0") == 0


def test_the_files_are_lf_utf8_and_end_with_a_newline(tmp_path: Path) -> None:
    root = make_reports(tmp_path / "reports")
    paths = results.write(results.build(root), tmp_path / "out")
    assert [p.name for p in paths] == ["results.json", "chart_models.json"]
    for path in paths:
        raw = path.read_bytes()
        assert raw.endswith(b"}\n")
        assert b"\r" not in raw


def test_the_design_counts_come_from_the_code(tmp_path: Path) -> None:
    built = results.build(make_reports(tmp_path / "reports"))
    design = built.results["design"]
    assert design["variants"] == len(MODELS)
    assert design["bootstrap_block_days"] == BLOCK_DAYS
    assert design["bootstrap_resamples"] == RESAMPLES
    assert design["valid_day_min_hours"] == MIN_HOURS
    assert design["features"] == len(FEATURE_COLUMNS)
    assert design["monitors"] == len(TRAINING_SITES)
    assert design["retrain_window_days"] == WINDOW_DAYS
    assert design["retrain_run_days"] == STREAK_DAYS
    assert list(design["grid_settings"]) == list(MODELS)
    assert design == results.design()


def test_each_grid_size_is_the_grid_its_tuner_searches() -> None:
    """The four tuners that need no table, built for real; the torch two by their constants."""
    sizes = results.design()["grid_settings"]
    for name in ("ridge", "forest", "xgboost", "lightgbm"):
        assert sizes[name] == len(MODELS[name](pd.DataFrame()).grid)
    assert (sizes["lstm"], sizes["tcn"]) == (len(tuning.LSTM_GRID), len(tuning.TCN_GRID))


def test_the_committed_design_keys_match_the_code() -> None:
    """A changed constant leaves the committed file stale until the writer is rerun."""
    committed = json.loads(Path("results/results.json").read_bytes())
    assert committed["design"] == results.design()


def test_the_cams_check_is_the_newest_full_report_and_never_a_timing_run(tmp_path: Path) -> None:
    root = make_reports(tmp_path / "reports")
    newer = {**CAMS_GAP, "last_day": "2026-12-01", "monitor_days": 2400, "mae_difference": -0.004}
    (root / "cams_gap" / "cams-gap-2026-12-03.json").write_text(json.dumps(newer), encoding="utf-8")
    (root / "cams_gap" / "cams-gap-2026-12-05-first2.json").write_text(
        json.dumps({**CAMS_GAP, "mae_difference": 9.9}), encoding="utf-8"
    )
    built = results.build(root)
    assert built.results["cams_check"] == {
        "first_day": "2026-04-03",
        "last_day": "2026-12-01",
        "monitor_days": 2400,
        "mae_gap": 0.0,
    }
    assert [k for k in built.results["sources"] if k.startswith("cams_gap/")] == [
        "cams_gap/cams-gap-2026-12-03.json"
    ]


def test_a_missing_cams_check_is_refused_by_name_even_beside_a_timing_run(tmp_path: Path) -> None:
    root = make_reports(tmp_path / "reports")
    (root / "cams_gap" / "cams-gap-2026-11-24.json").unlink()
    message = r"^report missing: cams_gap/cams-gap-\?\?\?\?-\?\?-\?\?\.json$"
    with pytest.raises(ReportableError, match=message):
        results.build(root)


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"first_day": "2026-04-04"}, "starts 2026-04-04, not 2026-04-03"),
        ({"first_day": None, "mae_difference": None}, "starts None, not 2026-04-03"),
    ],
)
def test_a_cams_check_not_from_the_first_as_issued_day_is_refused(
    tmp_path: Path, change: dict[str, Any], why: str
) -> None:
    root = make_reports(tmp_path / "reports")
    path = root / "cams_gap" / "cams-gap-2026-11-24.json"
    path.write_text(json.dumps({**CAMS_GAP, **change}), encoding="utf-8")
    message = rf"^cams_gap/cams-gap-2026-11-24\.json {why} \(D-052\)$"
    with pytest.raises(ReportableError, match=message):
        results.build(root)


def test_chart_one_keeps_full_precision_in_two_panels_and_no_test_point(tmp_path: Path) -> None:
    built = results.build(make_reports(tmp_path / "reports"))
    main, cams_rows = built.chart["panels"]
    assert (main["panel"], main["first_year"], main["last_year"]) == ("main", 2019, 2024)
    assert {bar["forecaster"]: bar["mae"] for bar in main["bars"]} == {
        **MODEL_MAE,
        "persistence": 3.456,
        "climatology": 4.004,
    }
    kinds = {bar["forecaster"]: bar["kind"] for bar in main["bars"]}
    assert kinds == {
        **dict.fromkeys(MODELS, "variant"),
        "persistence": "baseline",
        "climatology": "baseline",
    }
    assert main["test"] == {"forecaster": None, "mae": None}
    assert (cams_rows["panel"], cams_rows["first_year"], cams_rows["last_year"]) == (
        "cams_rows",
        2022,
        2024,
    )
    assert [(b["forecaster"], b["kind"], b["mae"]) for b in cams_rows["bars"]] == [
        *((name, "variant", CAMS_ROWS_MAE[name]) for name in MODELS),
        ("persistence", "baseline", 3.215),
        ("climatology", "baseline", 3.987),
        ("cams", "baseline", 4.444),
    ]


def test_the_schema_refuses_a_key_not_planned(tmp_path: Path) -> None:
    built = results.build(make_reports(tmp_path / "reports"))
    results.check(built.results)
    built.results["skew"]["surprise"] = 1.0
    with pytest.raises(ReportableError, match=r"^results\.json schema: refused at skew$"):
        results.check(built.results)


def test_the_schema_refuses_a_missing_key(tmp_path: Path) -> None:
    built = results.build(make_reports(tmp_path / "reports"))
    del built.results["validation"]["airnow"]
    with pytest.raises(ReportableError, match=r"^results\.json schema: refused at validation$"):
        results.check(built.results)


def test_the_test_period_and_live_keys_stay_null(tmp_path: Path) -> None:
    root = make_reports(tmp_path / "reports")
    (root / "cv" / "final_test.json").write_text(json.dumps({"test_mae": 1.0}), encoding="utf-8")
    built = results.build(root)

    def leaves(node: object) -> list[object]:
        if isinstance(node, dict):
            return [leaf for value in node.values() for leaf in leaves(value)]
        return [node]

    for key in ("test_vs", "live"):
        assert set(leaves(built.results[key])) == {None}
    headline = built.results["headline"]
    assert (headline["test_mae"], headline["skill_vs_persistence"]) == (None, None)
    assert "cv/final_test.json" not in built.results["sources"]


@pytest.mark.parametrize(
    ("damage", "message"),
    [
        (lambda r: (r / "cv" / "lstm.json").unlink(), r"^report missing: cv/lstm\.json$"),
        (lambda r: (r / "skew" / "airnow.json").unlink(), r"^report missing: skew/airnow\.json$"),
        (
            lambda r: [p.unlink() for p in (r / "validation").glob("validation_aqs_*.json")],
            r"^report missing: validation/validation_aqs_\*\.json$",
        ),
    ],
)
def test_a_missing_report_is_refused_by_name(tmp_path: Path, damage: Any, message: str) -> None:
    root = make_reports(tmp_path / "reports")
    damage(root)
    with pytest.raises(ReportableError, match=message):
        results.build(root)


def test_a_report_on_other_years_is_refused(tmp_path: Path) -> None:
    root = make_reports(tmp_path / "reports", model_years=YEARS[1:])
    with pytest.raises(
        ReportableError, match=r"^cv/ridge\.json covers 2020 to 2024, not 2019 to 2024$"
    ):
        results.build(root)


def test_the_committed_file_fits_the_schema() -> None:
    committed = json.loads(Path("results/results.json").read_bytes())
    results.check(committed)


def test_the_schema_file_is_valid_json_schema() -> None:
    jsonschema.Draft202012Validator.check_schema(results.schema())


def test_write_refuses_a_file_off_the_schema_and_writes_nothing(tmp_path: Path) -> None:
    built = results.build(make_reports(tmp_path / "reports"))
    built.results["live"]["as_of"] = "2026-12-30"
    out = tmp_path / "out"
    with pytest.raises(ReportableError, match=r"^results\.json schema: refused at live$"):
        results.write(built, out)
    assert not out.exists()


def test_the_newest_of_several_validation_reports_is_read(tmp_path: Path) -> None:
    root = make_reports(tmp_path / "reports")
    newest = {"source": "aqs", "rows_in": 2000, "rows_kept": 1990}
    path = root / "validation" / "validation_aqs_20261130T000000Z.json"
    path.write_text(json.dumps(newest), encoding="utf-8")
    built = results.build(root)
    assert built.results["validation"]["aqs"] == {
        "rows_in": 2000,
        "rows_kept": 1990,
        "rows_excluded": 10,
    }
    assert "validation/validation_aqs_20261130T000000Z.json" in built.results["sources"]
    assert "validation/validation_aqs_20261124T163841Z.json" not in built.results["sources"]


def test_a_baselines_report_on_other_years_is_refused_by_name(tmp_path: Path) -> None:
    root = make_reports(tmp_path / "reports")
    path = root / "cv" / "baselines.json"
    report = json.loads(path.read_bytes())
    report["main"]["folds"] = [f for f in report["main"]["folds"] if f["fold"] != 2024]
    path.write_text(json.dumps(report), encoding="utf-8")
    message = r"^cv/baselines\.json covers 2019 to 2023, not 2019 to 2024$"
    with pytest.raises(ReportableError, match=message):
        results.build(root)


def test_a_missing_top_level_key_is_refused_at_the_top_level(tmp_path: Path) -> None:
    built = results.build(make_reports(tmp_path / "reports"))
    del built.results["sources"]
    with pytest.raises(ReportableError, match=r"^results\.json schema: refused at the top level$"):
        results.check(built.results)


def test_the_files_are_indented_by_two_spaces(tmp_path: Path) -> None:
    root = make_reports(tmp_path / "reports")
    paths = results.write(results.build(root), tmp_path / "out")
    assert paths[0].read_bytes().startswith(b'{\n  "status": "development",\n  "design": {\n    ')
    assert paths[1].read_bytes().startswith(b'{\n  "panels": [\n    {\n      "panel": "main"')


def test_write_makes_nested_folders_and_rewrites_in_place(tmp_path: Path) -> None:
    root = make_reports(tmp_path / "reports")
    out = tmp_path / "a" / "b" / "results"
    first = [p.read_bytes() for p in results.write(results.build(root), out)]
    again = [p.read_bytes() for p in results.write(results.build(root), out)]
    assert first == again
    assert sorted(p.name for p in out.iterdir()) == ["chart_models.json", "results.json"]


def test_a_variant_report_without_cams_rows_is_refused(tmp_path: Path) -> None:
    root = make_reports(tmp_path / "reports")
    path = root / "cv" / "forest.json"
    report = json.loads(path.read_bytes())
    del report["cams_rows"]
    path.write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(
        ReportableError, match=r"^cv/forest\.json has no cams_rows section: rerun it \(#196\)$"
    ):
        results.build(root)


def test_a_variants_cams_rows_on_other_years_are_refused(tmp_path: Path) -> None:
    root = make_reports(tmp_path / "reports")
    path = root / "cv" / "tcn.json"
    report = json.loads(path.read_bytes())
    report["cams_rows"]["folds"] = [f for f in report["cams_rows"]["folds"] if f["fold"] != 2022]
    path.write_text(json.dumps(report), encoding="utf-8")
    message = r"^cv/tcn\.json's cams_rows covers 2023 to 2024, not 2022 to 2024$"
    with pytest.raises(ReportableError, match=message):
        results.build(root)


def test_the_headline_is_d010s_choice_from_each_variants_own_folds(tmp_path: Path) -> None:
    """Forest ties XGBoost (the lowest mean) within one paired SE, so the simpler forest wins."""
    best = MODEL_MAE["xgboost"]
    forest = [best + n for n in (0.3, -0.3, 0.3, -0.3, 0.3, -0.25)]
    built = results.build(make_reports(tmp_path / "reports", yearly={"forest": forest}))
    assert built.results["headline"] == {
        "model": "forest",
        "reason": "ties xgboost within one paired standard error and is simpler",
        "test_mae": None,
        "skill_vs_persistence": None,
    }
    results.check(built.results)


def test_the_schema_refuses_a_model_d010_does_not_list(tmp_path: Path) -> None:
    built = results.build(make_reports(tmp_path / "reports"))
    built.results["headline"]["model"] = "forecasts_only"
    with pytest.raises(ReportableError, match=r"^results\.json schema: refused at headline/model$"):
        results.check(built.results)


def test_the_schemas_headline_models_are_d010s_six() -> None:
    allowed = results.schema()["properties"]["headline"]["properties"]["model"]["enum"]
    assert allowed == list(SIMPLICITY)


def test_the_headline_pairs_folds_by_year_whatever_their_order_in_a_report(
    tmp_path: Path,
) -> None:
    """Forest is 0.05 behind XGBoost every year: no tie. Paired by position, its reversed folds
    would scatter that gap and call it one. Ridge is 0.5 behind every year, out of the way."""
    xgb = [2.1, 2.4, 3.9, 2.2, 2.0, 2.6]
    root = make_reports(
        tmp_path / "reports",
        yearly={
            "xgboost": xgb,
            "forest": [x + 0.05 for x in xgb],
            "ridge": [x + 0.5 for x in xgb],
        },
    )
    path = root / "cv" / "forest.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    report["folds"].reverse()
    path.write_text(json.dumps(report), encoding="utf-8")
    assert results.build(root).results["headline"]["model"] == "xgboost"


def test_the_files_hold_characters_as_utf_8_not_escapes() -> None:
    """#350: the docs show the results' text as written; `\\u00b5` would reach a reader."""
    assert results._text({"unit": "µg/m³"}) == '{\n  "unit": "µg/m³"\n}\n'.encode()

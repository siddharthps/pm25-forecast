"""One model's nested CV run, its report and its MLflow run (#24, T18; D-010, D-066, D-072).

`run_models.evaluate` scores one tuned model next to persistence on the 2019-2024 folds, and
keeps each year's chosen setting and every inner score. The tests tune a constant forecaster,
whose MAE on any rows is known exactly: every year is labelled 50 but 2022 (56), so 50 is
chosen every year, its yearly MAEs are 0, 0, 0, 6, 0, 0 (CV MAE 1, SE 1), and persistence's
(D-1's mean, 5) are 45 but 51 in 2022. CAMS forecasts 53 from 2022-08-01 (D-065's CAMS rows,
#196): there the model's MAEs are 6, 0, 0 (mean 2), persistence's 51, 45, 45 (47), CAMS's 3.

`evaluated` runs once per test (0.5 s): shared more widely, mutmut credits only the first test
using it, and the rest never meet its mutants (#171).
"""

import json
import os
import shutil
from pathlib import Path
from types import ModuleType

import pandas as pd
import pytest

from airwatch.errors import ReportableError
from airwatch.features.history import TABLE_NAME
from airwatch.observations.sites import TRAINING_SITES
from airwatch.training import run_cv, run_models
from airwatch.training.cv import Forecaster, fold_means, rescore
from airwatch.training.models import SEED
from airwatch.training.sequence import LSTMForecaster, TCNForecaster
from airwatch.training.split import TestYearError
from airwatch.training.tuning import Setting, Tuned
from tests.unit.training.test_sequence import daily
from tests.unit.training.test_tuning import GRID, constant, days_table

LABELS = dict.fromkeys(range(2009, 2025), 50.0) | {2022: 56.0}
YEARS = list(range(2019, 2025))


CAMS_FIRST = pd.Timestamp("2022-08-01")


def table(last: int = 2024) -> pd.DataFrame:
    out = days_table(2009, last, LABELS | {2025: 50.0})
    out.insert(0, "site_id", TRAINING_SITES[0])
    out["cams_mean"] = (out["target_day"] >= CAMS_FIRST).map({True: 53.0, False: float("nan")})
    return out


@pytest.fixture
def evaluated() -> run_models.Evaluation:
    return run_models.evaluate(table(), "constant", Tuned(GRID, constant))


def test_each_year_is_scored_next_to_persistence(
    evaluated: run_models.Evaluation,
) -> None:
    summary, _, _ = evaluated
    folds = pd.DataFrame(summary["folds"])
    model = folds[folds["forecast"] == "constant"].set_index("fold")["mae"]
    base = folds[folds["forecast"] == "persistence"].set_index("fold")["mae"]
    assert model.to_dict() == pytest.approx(dict.fromkeys(YEARS, 0.0) | {2022: 6.0})
    assert base.to_dict() == pytest.approx(dict.fromkeys(YEARS, 45.0) | {2022: 51.0})
    assert summary["model"] == "constant"
    assert summary["cv_mae"] == pytest.approx(1.0)
    assert summary["cv_mae_se"] == pytest.approx(1.0)
    assert summary["cv_persistence_mae"] == pytest.approx(46.0)
    assert summary["cv_skill"] == pytest.approx(1 - 1.0 / 46.0)


def test_the_same_forecasts_are_scored_on_cams_rows_beside_cams(
    evaluated: run_models.Evaluation,
) -> None:
    summary, _, _ = evaluated
    folds = pd.DataFrame(summary["cams_rows"]["folds"])
    by = {f: g.set_index("fold")["mae"].to_dict() for f, g in folds.groupby("forecast")}
    assert by == {
        "constant": pytest.approx({2022: 6.0, 2023: 0.0, 2024: 0.0}),
        "persistence": pytest.approx({2022: 51.0, 2023: 45.0, 2024: 45.0}),
        "cams": pytest.approx({2022: 3.0, 2023: 3.0, 2024: 3.0}),
    }
    first = folds[(folds["fold"] == 2022) & (folds["forecast"] == "cams")]["n"].item()
    assert first == (pd.Timestamp("2022-12-31") - CAMS_FIRST).days + 1
    means = summary["cams_rows"]["means"]
    assert {k: v["mae"] for k, v in means.items()} == pytest.approx(
        {"constant": 2.0, "persistence": 47.0, "cams": 3.0}
    )
    assert {k: v["folds"] for k, v in means.items()} == dict.fromkeys(means, 3)


def test_a_table_without_cams_means_is_refused_before_any_fit() -> None:
    fits: list[int] = []

    def counted(setting: Setting) -> Forecaster:
        fits.append(1)
        return constant(setting)

    message = r"^the run table has no cams_mean column \(D-065, #196\)$"
    with pytest.raises(ReportableError, match=message):
        run_models.evaluate(table().drop(columns="cams_mean"), "constant", Tuned(GRID, counted))
    assert fits == []


def test_each_years_choice_is_kept_with_its_place_in_the_grid(
    evaluated: run_models.Evaluation,
) -> None:
    summary, _, _ = evaluated
    assert summary["grid"] == [dict(s) for s in GRID]
    assert summary["chosen"] == {y: {"place": 1, "setting": {"c": 50.0}} for y in YEARS}


def test_every_inner_score_is_kept(evaluated: run_models.Evaluation) -> None:
    _, inner, _ = evaluated
    assert len(inner) == len(YEARS) * 3 * len(GRID)
    assert sorted(inner["year"].unique()) == YEARS
    row = inner[(inner["year"] == 2023) & (inner["inner_year"] == 2022) & (inner["setting"] == 1)]
    assert row["mae"].tolist() == pytest.approx([6.0])


def test_a_2025_row_stops_the_run_before_any_fit() -> None:
    fits: list[int] = []

    def counted(setting: Setting) -> Forecaster:
        fits.append(1)
        return constant(setting)

    with pytest.raises(TestYearError):
        run_models.evaluate(table(last=2025), "constant", Tuned(GRID, counted))
    assert fits == []


REPORT_MD = """# constant in nested CV (2019-2024)

CV MAE 1.000 ± 1.000 (SE, 6 folds); persistence 46.000.

On CAMS's rows (2022-2024, D-065): constant 2.000, persistence 47.000, CAMS 3.000.

| Year | Setting | MAE | Persistence MAE |
| ---: | ---: | ---: | ---: |
| 2019 | 1 | 0.000 | 45.000 |
| 2020 | 1 | 0.000 | 45.000 |
| 2021 | 1 | 0.000 | 45.000 |
| 2022 | 1 | 6.000 | 51.000 |
| 2023 | 1 | 0.000 | 45.000 |
| 2024 | 1 | 0.000 | 45.000 |

Settings (by place in the grid):

0. `{"c": 10.0}`
1. `{"c": 50.0}`
2. `{"c": 100.0}`
"""


def test_the_report_holds_the_summary_and_the_inner_scores(
    evaluated: run_models.Evaluation, tmp_path: Path
) -> None:
    """In a fresh clone `data/reports/` doesn't exist; a second run overwrites the first."""
    summary, inner, _ = evaluated
    out = tmp_path / "data" / "reports" / "cv"
    run_models.save_report(evaluated, out)
    paths = run_models.save_report(evaluated, out)
    assert [p.name for p in paths] == [
        "constant.json",
        "constant.md",
        "constant_inner.csv",
        "constant_forecasts.parquet",
    ]
    assert sorted(p.name for p in out.iterdir()) == sorted(p.name for p in paths)
    saved = json.loads((out / "constant.json").read_bytes().decode("utf-8"))
    assert saved == json.loads(run_cv.to_json(summary))
    assert saved["chosen"]["2022"] == {"place": 1, "setting": {"c": 50.0}}
    assert (out / "constant.md").read_bytes() == REPORT_MD.encode("utf-8")
    raw = (out / "constant_inner.csv").read_bytes()
    assert raw.splitlines()[0] == b"year,inner_year,setting,n,mae"
    assert b"\r" not in raw
    pd.testing.assert_frame_equal(pd.read_csv(out / "constant_inner.csv"), inner, check_dtype=False)


def test_the_saved_forecasts_rescore_to_the_reports_numbers_exactly(
    evaluated: run_models.Evaluation, tmp_path: Path
) -> None:
    """#201's known-number check: the parquet file alone gives back every fold's scores, on all
    exam rows and on CAMS's, and the CAMS-rows means, with no fit."""
    summary, _, forecasts = evaluated
    run_models.save_report(evaluated, tmp_path)
    saved = pd.read_parquet(tmp_path / "constant_forecasts.parquet")
    pd.testing.assert_frame_equal(saved, forecasts)
    assert list(saved.columns) == [
        "fold",
        "site_id",
        "target_day",
        "label",
        "persistence",
        "constant",
        "cams",
        "in_subset",
    ]
    assert sorted(saved["fold"].unique()) == YEARS
    main, on_cams = rescore(saved, ("persistence", "constant"), extra=("cams",))
    pd.testing.assert_frame_equal(main, pd.DataFrame(summary["folds"]))
    pd.testing.assert_frame_equal(on_cams, pd.DataFrame(summary["cams_rows"]["folds"]))
    means = {str(k): v for k, v in fold_means(on_cams).to_dict("index").items()}
    assert json.loads(run_cv.to_json(means)) == json.loads(
        run_cv.to_json(summary["cams_rows"]["means"])
    )


def test_a_test_year_forecast_is_refused_before_any_file_is_written(
    evaluated: run_models.Evaluation, tmp_path: Path
) -> None:
    """D-008: the CV years only; a 2025 row never reaches data/reports/."""
    late = evaluated.forecasts.copy()
    late.loc[late.index[-1], "target_day"] = pd.Timestamp("2025-01-01")
    out = tmp_path / "cv"
    with pytest.raises(TestYearError, match=r"^outside_dev_period: 1 target day"):
        run_models.save_report(evaluated._replace(forecasts=late), out)
    assert not out.exists()


def test_the_command_takes_one_known_model() -> None:
    assert run_models.parse_args(["--model", "forest"]).model == "forest"
    assert sorted(run_models.MODELS) == ["forest", "lightgbm", "lstm", "ridge", "tcn", "xgboost"]
    for argv in (["--model", "transformer"], []):
        with pytest.raises(SystemExit) as exit_info:
            run_models.parse_args(argv)
        assert exit_info.value.code == 2, argv


def test_the_help_names_the_command(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        run_models.parse_args(["--help"])
    assert exit_info.value.code == 0
    assert "One model in nested CV on the real history" in capsys.readouterr().out


@pytest.mark.mlflow
def test_the_run_is_logged_with_its_folds_choices_and_files(
    evaluated: run_models.Evaluation,
    tracking: ModuleType,
    mlflow_template: Path,
    tmp_path: Path,
) -> None:
    db = tmp_path / "mlflow.db"
    shutil.copyfile(mlflow_template, db)
    summary = evaluated.summary
    summary["seconds"] = 12.5
    summary["cpu_seconds"] = 40.25
    run_id = run_models.log_run(
        evaluated,
        db=db,
        artifacts=(tmp_path / "files").as_uri(),
        fixed={"trees": 300},
    )
    assert tracking.run_exists(db, run_id)
    mlflow = tracking.mlflow
    run = mlflow.get_run(run_id)
    assert run.info.run_name == "constant"
    assert run.data.params["model"] == "constant"
    assert run.data.params["grid_size"] == "3"
    assert run.data.params["feature_table"] == TABLE_NAME
    assert run.data.params["trees"] == "300"
    assert run.data.metrics["seconds"] == pytest.approx(12.5)
    assert run.data.metrics["cpu_seconds"] == pytest.approx(40.25)
    assert json.loads(run.data.params["chosen_2022"]) == {"c": 50.0}
    assert run.data.metrics["cv_mae"] == pytest.approx(1.0)
    assert run.data.metrics["cv_mae_se"] == pytest.approx(1.0)
    assert run.data.metrics["cv_persistence_mae"] == pytest.approx(46.0)
    assert run.data.metrics["cams_rows_mae"] == pytest.approx(2.0)
    assert run.data.metrics["cams_rows_persistence_mae"] == pytest.approx(47.0)
    assert run.data.metrics["cams_rows_cams_mae"] == pytest.approx(3.0)
    client = mlflow.MlflowClient()
    for metric, expected in (
        ("mae", dict.fromkeys(YEARS, 0.0) | {2022: 6.0}),
        ("persistence_mae", dict.fromkeys(YEARS, 45.0) | {2022: 51.0}),
    ):
        history = client.get_metric_history(run_id, metric)
        assert sorted(m.step for m in history) == YEARS, metric
        assert {m.step: m.value for m in history} == pytest.approx(expected), metric
    files = {p.name: p.read_bytes() for p in (tmp_path / "files").rglob("*") if p.is_file()}
    report = run_models.save_report(evaluated, tmp_path / "report")
    assert files == {p.name: p.read_bytes() for p in report}


def test_each_model_logs_its_fixed_settings() -> None:
    assert run_models.FIXED["ridge"] == {}
    assert run_models.FIXED["forest"] == {"trees": 300, "seed": SEED}
    boosted = {"learning_rate": 0.05, "columns_per_tree": 0.8, "row_sampling": 1.0, "seed": SEED}
    assert run_models.FIXED["xgboost"] == boosted
    assert run_models.FIXED["lightgbm"] == boosted
    assert set(run_models.FIXED) == set(run_models.MODELS)
    assert run_models.FIXED["lstm"] == {
        "max_epochs": 100,
        "patience": 10,
        "learning_rate": 0.001,
        "batch": 256,
        "layers": 1,
        "dropout": 0.2,
        "loss": "squared_error",
        "seed": SEED,
        "threads": 1,
        "workers": 6,
    }
    assert run_models.FIXED["tcn"] == {
        "max_epochs": 100,
        "patience": 10,
        "learning_rate": 0.001,
        "batch": 256,
        "kernel": 3,
        "filters_per_block": 1,
        "dropout": 0.2,
        "dropout_at": "head",
        "loss": "squared_error",
        "seed": SEED,
        "threads": 1,
        "workers": 6,
    }


def test_each_model_is_built_from_the_run_table() -> None:
    """The LSTM and the TCN get the table's inputs (no label); the others need nothing."""
    table = daily("2018-01-01", "2018-01-10")
    for name, build in run_models.MODELS.items():
        assert build(table).grid, name
    fn = run_models.MODELS["lstm"](table).make({"window": 7, "hidden": 16})
    assert isinstance(fn, LSTMForecaster)
    assert "label" not in fn.inputs
    assert len(fn.inputs) == len(table)
    tcn = run_models.MODELS["tcn"](table).make({"window": 7, "channels": 8})
    assert isinstance(tcn, TCNForecaster)
    assert "label" not in tcn.inputs
    assert len(tcn.inputs) == len(table)


def test_the_inner_scores_end_lines_with_lf_on_every_system(
    evaluated: run_models.Evaluation, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#350: pandas ends CSV lines with `os.linesep` unless told; Windows' would add a CR."""
    monkeypatch.setattr(os, "linesep", "\r\n")
    run_models.save_report(evaluated, tmp_path)
    raw = (tmp_path / "constant_inner.csv").read_bytes()
    assert b"\r" not in raw
    assert raw.endswith(b"\n")

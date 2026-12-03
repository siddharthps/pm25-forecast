"""One model's nested CV run, its report and its MLflow run (#24, T18; D-010, D-066, D-072).

`run_models.evaluate` scores one tuned model next to persistence on the 2019-2024 folds, and
keeps each year's chosen setting and every inner score. The tests tune a constant forecaster,
whose MAE on any rows is known exactly: every year is labelled 50 but 2022 (56), so 50 is
chosen every year, its yearly MAEs are 0, 0, 0, 6, 0, 0 (CV MAE 1, SE 1), and persistence's
(D-1's mean, 5) are 45 but 51 in 2022.
"""

import json
import shutil
from pathlib import Path
from types import ModuleType
from typing import Any

import pandas as pd
import pytest

from airwatch.training import run_models
from airwatch.training.cv import Forecaster
from airwatch.training.split import TestYearError
from airwatch.training.tuning import Setting, Tuned
from tests.unit.training.test_tuning import GRID, constant, days_table

LABELS = dict.fromkeys(range(2009, 2025), 50.0) | {2022: 56.0}
YEARS = list(range(2019, 2025))


def table(last: int = 2024) -> pd.DataFrame:
    return days_table(2009, last, LABELS | {2025: 50.0})


@pytest.fixture(scope="module")
def evaluated() -> tuple[dict[str, Any], pd.DataFrame]:
    return run_models.evaluate(table(), "constant", Tuned(GRID, constant))


def test_each_year_is_scored_next_to_persistence(
    evaluated: tuple[dict[str, Any], pd.DataFrame],
) -> None:
    summary, _ = evaluated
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


def test_each_years_choice_is_kept_with_its_place_in_the_grid(
    evaluated: tuple[dict[str, Any], pd.DataFrame],
) -> None:
    summary, _ = evaluated
    assert summary["grid"] == [dict(s) for s in GRID]
    assert summary["chosen"] == {y: {"place": 1, "setting": {"c": 50.0}} for y in YEARS}


def test_every_inner_score_is_kept(evaluated: tuple[dict[str, Any], pd.DataFrame]) -> None:
    _, inner = evaluated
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


def test_the_report_holds_the_summary_and_the_inner_scores(
    evaluated: tuple[dict[str, Any], pd.DataFrame], tmp_path: Path
) -> None:
    summary, inner = evaluated
    paths = run_models.save_report(summary, inner, tmp_path / "cv")
    assert sorted(p.name for p in paths) == [
        "constant.json",
        "constant.md",
        "constant_inner.csv",
    ]
    saved = json.loads((tmp_path / "cv" / "constant.json").read_text("utf-8"))
    assert saved["cv_mae"] == pytest.approx(1.0)
    assert saved["chosen"]["2022"] == {"place": 1, "setting": {"c": 50.0}}
    assert len(pd.read_csv(tmp_path / "cv" / "constant_inner.csv")) == len(inner)
    md = (tmp_path / "cv" / "constant.md").read_text("utf-8")
    assert "| 2022 | 1 | 6.000 | 51.000 |" in md
    assert "CV MAE 1.000 ± 1.000 (SE, 6 folds); persistence 46.000" in md


def test_the_command_takes_one_known_model() -> None:
    assert run_models.parse_args(["--model", "forest"]).model == "forest"
    assert sorted(run_models.MODELS) == ["forest", "ridge"]
    with pytest.raises(SystemExit) as exit_info:
        run_models.parse_args(["--model", "lstm"])
    assert exit_info.value.code == 2


@pytest.mark.mlflow
def test_the_run_is_logged_with_its_folds_choices_and_files(
    evaluated: tuple[dict[str, Any], pd.DataFrame],
    tracking: ModuleType,
    mlflow_template: Path,
    tmp_path: Path,
) -> None:
    db = tmp_path / "mlflow.db"
    shutil.copyfile(mlflow_template, db)
    summary, inner = evaluated
    run_id = run_models.log_run(summary, inner, db=db, artifacts=(tmp_path / "files").as_uri())
    assert tracking.run_exists(db, run_id)
    mlflow = tracking.mlflow
    run = mlflow.get_run(run_id)
    assert run.info.run_name == "constant"
    assert run.data.params["model"] == "constant"
    assert run.data.params["grid_size"] == "3"
    assert json.loads(run.data.params["chosen_2022"]) == {"c": 50.0}
    assert run.data.metrics["cv_mae"] == pytest.approx(1.0)
    assert run.data.metrics["cv_mae_se"] == pytest.approx(1.0)
    assert run.data.metrics["cv_persistence_mae"] == pytest.approx(46.0)
    history = mlflow.MlflowClient().get_metric_history(run_id, "mae")
    assert {m.step: m.value for m in history} == pytest.approx(
        dict.fromkeys(YEARS, 0.0) | {2022: 6.0}
    )
    names = sorted(p.name for p in (tmp_path / "files").rglob("*") if p.is_file())
    assert names == ["constant.json", "constant_inner.csv"]

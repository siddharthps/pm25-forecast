"""The headline's final fit, by D-082 (#207).

The model is D-010's choice from `results.json`. Its training rows are the outer fold's for the
year after the data (2025): every labelled row through 30 December 2024, as CV's folds. The
setting is chosen by the same nested tuning, needing no row of that year. Fitted for a year the
data holds, it forecasts exactly what CV's call does: the recipe, not a copy of it.
"""

from __future__ import annotations

import io
import json
import shutil
from datetime import date
from pathlib import Path
from types import ModuleType

import numpy as np
import pandas as pd
import pytest

from airwatch.training import final_fit
from airwatch.training.cv import Forecaster
from airwatch.training.sequence import inputs_from
from airwatch.training.split import DEV_FIRST, VALIDATION_YEARS, Fold, folds, outer_fold
from airwatch.training.tuning import Setting, Tuned
from tests.unit.training.test_sequence import daily, small, split


def test_the_final_year_is_the_one_after_the_data() -> None:
    assert final_fit.FINAL_YEAR == 2025


def test_the_outer_fold_of_a_year_is_cvs() -> None:
    assert outer_fold(2025) == Fold(
        year=2025,
        train_first=DEV_FIRST,
        train_last=date(2024, 12, 30),
        valid_first=date(2025, 1, 1),
        valid_last=date(2025, 12, 31),
    )
    assert folds() == [outer_fold(y) for y in VALIDATION_YEARS]


def test_the_training_rows_are_every_labelled_row_before_the_gap_day() -> None:
    table = daily("2023-12-25", "2024-12-31")
    table.loc[table.index[:4], "label"] = np.nan
    rows = final_fit.training_rows(table, 2025)
    expected = table[(table["target_day"] <= "2024-12-30") & table["label"].notna()]
    pd.testing.assert_frame_equal(rows, expected)


def results_file(tmp_path: Path, model: str | None) -> Path:
    path = tmp_path / "results.json"
    path.write_text(json.dumps({"headline": {"model": model}}), encoding="utf-8")
    return path


def test_the_model_is_d010s_choice_from_results_json(tmp_path: Path) -> None:
    assert final_fit.headline_model(results_file(tmp_path, "tcn")) == "tcn"


def test_no_choice_yet_is_refused(tmp_path: Path) -> None:
    with pytest.raises(final_fit.FinalFitError, match=r"^no_headline: results\.json has none$"):
        final_fit.headline_model(results_file(tmp_path, None))


def test_a_model_without_a_file_format_is_refused() -> None:
    table = daily("2018-01-01", "2018-01-10")
    with pytest.raises(
        final_fit.FinalFitError, match=r"^no_model_file: ridge has no file format yet$"
    ):
        final_fit.fit_final(table, "ridge", Tuned(({},), lambda _s: small(table)), year=2019)


@pytest.mark.lstm
def test_fitted_for_a_year_the_data_holds_it_forecasts_as_cv_did() -> None:
    """The known-number check in small: fold 2019 by `fit_final` and by CV's call agree."""
    table = daily("2014-01-01", "2019-03-31")
    grid = ({"window": 3, "channels": 2}, {"window": 3, "channels": 4})

    def make(setting: Setting) -> Forecaster:
        return small(inputs_from(table), "tcn", size=int(setting["channels"]))

    tuned_cv = Tuned(grid, make)
    train, valid = split(table)
    cv_forecast = tuned_cv(train, valid).to_numpy()
    final = final_fit.fit_final(table, "tcn", Tuned(grid, make), year=2019)
    assert (final.name, final.year) == ("tcn", 2019)
    assert final.setting == tuned_cv.chosen[2019]
    pd.testing.assert_frame_equal(final.inner, tuned_cv.inner)
    np.testing.assert_array_equal(final.model.forecast(final.fitted, valid), cv_forecast)


@pytest.mark.mlflow
def test_the_final_fit_is_logged_with_its_setting_scores_and_file(
    tracking: ModuleType, mlflow_template: Path, tmp_path: Path
) -> None:
    db = tmp_path / "mlflow.db"
    shutil.copyfile(mlflow_template, db)
    model_path = tmp_path / "tcn_final.bin"
    model_path.write_bytes(b"model bytes")
    inner = pd.DataFrame(
        {
            "year": [2025] * 2,
            "inner_year": [2022, 2023],
            "setting": [0, 0],
            "n": [5, 6],
            "mae": [1.5, 2.5],
        }
    )
    run_id = final_fit.log_final(
        name="tcn",
        year=2025,
        setting={"window": 14, "channels": 16},
        inner=inner,
        model_path=model_path,
        db=db,
        artifacts=(tmp_path / "files").as_uri(),
    )
    run = tracking.mlflow.get_run(run_id)
    assert run.info.run_name == "tcn final"
    assert run.data.params["model"] == "tcn"
    assert run.data.params["fit_for_year"] == "2025"
    assert json.loads(run.data.params["setting"]) == {"window": 14, "channels": 16}
    assert run.data.params["sha256"] == final_fit.sha256(b"model bytes")
    files = {p.name: p.read_bytes() for p in (tmp_path / "files").rglob("*") if p.is_file()}
    assert files["tcn_final.bin"] == b"model bytes"
    pd.testing.assert_frame_equal(pd.read_csv(io.BytesIO(files["inner.csv"])), inner)

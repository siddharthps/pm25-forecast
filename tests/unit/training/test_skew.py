"""T22's skew measurement (#28; D-077): monthly folds in 2024, three scores, two paired gaps."""

from __future__ import annotations

import json
import math
import re
from datetime import date, timedelta
from functools import partial
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from airwatch.errors import ReportableError
from airwatch.features.build import FEATURE_COLUMNS
from airwatch.training import models, skew, tuning
from airwatch.training.cv import MissingForecastError
from airwatch.training.split import TestYearError
from airwatch.training.tuning import XGB_GRID

A, B = "040130019", "040131003"
ERA5_TEMP, GFS_TEMP = 20.0, 25.0


def tables(
    first: date = date(2023, 11, 1), last: date = date(2024, 12, 31)
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """An ERA5 and a GFS table on the same rows: equal but for the weather (temp_mean marks it)."""
    rows = []
    for k in range((last - first).days + 1):
        day = first + timedelta(days=k)
        for i, site in enumerate((A, B)):
            label = 5.0 + (k % 7) + i
            row: dict[str, object] = dict.fromkeys(FEATURE_COLUMNS, 0.0)
            row |= {"site_id": site, "target_day": day, "label": label, "pm_mean_d1": label - 1}
            row["monitor"] = site
            rows.append(row)
    era5 = pd.DataFrame(rows)
    era5["temp_mean"] = ERA5_TEMP
    gfs = era5[era5["target_day"] >= skew.B_FIRST].copy().reset_index(drop=True)
    gfs["temp_mean"] = GFS_TEMP
    return era5, gfs


class Spy:
    """A stand-in model: forecasts its training labels' mean plus the row's temp_mean.

    It records every training frame and every frame it forecasts, with the fit it came from.
    """

    def __init__(self) -> None:
        self.trained: list[pd.DataFrame] = []
        self.predicted: list[tuple[int, pd.DataFrame]] = []

    def __call__(self, train: pd.DataFrame) -> skew.Predict:
        fit_id = len(self.trained)
        self.trained.append(train.copy())
        level = float(train["label"].mean())

        def predict(valid: pd.DataFrame) -> pd.Series:
            self.predicted.append((fit_id, valid.copy()))
            return pd.Series(level + valid["temp_mean"].to_numpy(float), index=valid.index)

        return predict


def test_the_setting_is_xgboosts_2024_fold_choice() -> None:
    assert skew.SETTING is XGB_GRID[16]
    assert dict(skew.SETTING) == {"max_depth": 5, "min_child_weight": 5, "n_estimators": 500}


def test_the_folds_are_july_to_december_2024_with_a_gap_day() -> None:
    folds = skew.month_folds()
    assert [f.label for f in folds] == [f"2024-{m:02d}" for m in range(7, 13)]
    july, december = folds[0], folds[-1]
    assert (july.train_last, july.valid_first, july.valid_last) == (
        date(2024, 6, 29),
        date(2024, 7, 1),
        date(2024, 7, 31),
    )
    assert (december.train_last, december.valid_first, december.valid_last) == (
        date(2024, 11, 29),
        date(2024, 12, 1),
        date(2024, 12, 31),
    )
    for f in folds:
        assert f.valid_first - f.train_last == timedelta(days=2)


def test_each_fold_trains_a_on_era5_from_2009_and_b_on_gfs_from_the_archives_start() -> None:
    era5, gfs = tables()
    spy = Spy()
    skew.measure(era5, gfs, fit=spy)
    assert len(spy.trained) == 2 * len(skew.month_folds())
    for fold, a_train, b_train in zip(
        skew.month_folds(), spy.trained[0::2], spy.trained[1::2], strict=True
    ):
        assert (a_train["temp_mean"] == ERA5_TEMP).all()
        assert a_train["target_day"].min() == era5["target_day"].min()
        assert a_train["target_day"].max() == fold.train_last
        assert (b_train["temp_mean"] == GFS_TEMP).all()
        assert b_train["target_day"].min() == skew.B_FIRST
        assert b_train["target_day"].max() == fold.train_last
        assert a_train["label"].notna().all()
        assert b_train["label"].notna().all()


def test_b_never_trains_on_a_gfs_row_before_the_archives_first_day() -> None:
    era5, gfs = tables()
    early = era5[era5["target_day"] == date(2024, 1, 10)].assign(temp_mean=GFS_TEMP)
    spy = Spy()
    skew.measure(era5, pd.concat([early, gfs], ignore_index=True), fit=spy)
    for b_train in spy.trained[1::2]:
        assert b_train["target_day"].min() == skew.B_FIRST


def test_rows_without_a_label_never_reach_either_fit() -> None:
    era5, gfs = tables()
    for t in (era5, gfs):
        t.loc[t["target_day"] == date(2024, 3, 3), "label"] = np.nan
    spy = Spy()
    skew.measure(era5, gfs, fit=spy)
    for train in spy.trained:
        assert train["label"].notna().all()
        assert date(2024, 3, 3) not in set(train["target_day"])


def test_a_fold_without_exam_rows_is_refused_not_skipped() -> None:
    era5, gfs = tables()
    for t in (era5, gfs):
        t.loc[t["target_day"] >= date(2024, 12, 1), "label"] = np.nan
    with pytest.raises(skew.NoExamRowsError, match="2024-12") as caught:
        skew.measure(era5, gfs, fit=Spy())
    assert isinstance(caught.value, ReportableError)


def test_a_starts_no_earlier_than_the_development_period() -> None:
    assert date(2009, 1, 1) == skew.A_FIRST
    assert date(2024, 1, 20) == skew.B_FIRST


def test_one_fitted_a_forecasts_era5_and_gfs_inputs_on_the_same_exam_rows() -> None:
    era5, gfs = tables()
    spy = Spy()
    skew.measure(era5, gfs, fit=spy)
    by_fit: dict[int, list[pd.DataFrame]] = {}
    for fit_id, frame in spy.predicted:
        by_fit.setdefault(fit_id, []).append(frame)
    keys = ["site_id", "target_day"]
    for fold_no, fold in enumerate(skew.month_folds()):
        a_era5, a_gfs = by_fit[2 * fold_no]
        (b_gfs,) = by_fit[2 * fold_no + 1]
        assert (a_era5["temp_mean"] == ERA5_TEMP).all()
        assert (a_gfs["temp_mean"] == GFS_TEMP).all()
        assert (b_gfs["temp_mean"] == GFS_TEMP).all()
        for frame in (a_gfs, b_gfs):
            pd.testing.assert_frame_equal(
                frame[keys].reset_index(drop=True), a_era5[keys].reset_index(drop=True)
            )
        assert a_era5["target_day"].between(fold.valid_first, fold.valid_last).all()


def test_every_forecast_is_scored_on_the_same_rows_with_skill_against_persistence() -> None:
    era5, gfs = tables()
    results = skew.measure(era5, gfs, fit=Spy())
    assert list(results["forecast"].unique()) == list(skew.FORECASTS)
    per_fold = results.groupby("fold")["n"].nunique()
    assert (per_fold == 1).all()
    july = results[results["fold"] == "2024-07"].set_index("forecast")
    assert july.loc["persistence", "mae"] == pytest.approx(1.0)
    assert july.loc["persistence", "skill"] == pytest.approx(0.0)


def test_rows_without_a_label_or_a_d1_mean_are_not_exam_rows() -> None:
    era5, gfs = tables()
    july_first = (gfs["target_day"] == date(2024, 7, 1)) & (gfs["site_id"] == A)
    for t in (era5, gfs):
        mask = (t["target_day"] == date(2024, 7, 1)) & (t["site_id"] == A)
        t.loc[mask, "pm_mean_d1"] = np.nan
    assert july_first.sum() == 1
    results = skew.measure(era5, gfs, fit=Spy())
    july = results[results["fold"] == "2024-07"]
    assert set(july["n"]) == {31 * 2 - 1}


@pytest.mark.parametrize("blank_in", ["gfs", "era5"])
def test_a_value_blank_in_one_table_only_is_refused(blank_in: str) -> None:
    """Blank in both is equal; blank on one side only is a difference (#316)."""
    era5, gfs = tables()
    table = gfs if blank_in == "gfs" else era5
    table.loc[table["target_day"] == date(2024, 8, 3), "pm_mean_d1"] = np.nan
    with pytest.raises(skew.TablesDifferError, match=r"^pm_mean_d1 differs on 2 row\(s\)$"):
        skew.measure(era5, gfs, fit=Spy())


@pytest.mark.parametrize("column", ["label", "pm_mean_d1", "doy_sin", "monitor"])
def test_tables_differing_outside_the_weather_are_refused(column: str) -> None:
    era5, gfs = tables()
    row = gfs.index[gfs["target_day"] == date(2024, 8, 3)][0]
    gfs.loc[row, column] = "x" if column == "monitor" else 999.0
    with pytest.raises(skew.TablesDifferError, match=column) as caught:
        skew.measure(era5, gfs, fit=Spy())
    assert isinstance(caught.value, ReportableError)


def test_a_gfs_row_missing_from_the_era5_table_is_refused() -> None:
    era5, gfs = tables()
    era5 = era5[era5["target_day"] != date(2024, 9, 9)]
    with pytest.raises(skew.TablesDifferError, match="missing"):
        skew.measure(era5, gfs, fit=Spy())


def test_a_2025_row_is_refused_before_any_fit() -> None:
    era5, gfs = tables()
    extra = gfs.tail(1).assign(target_day=date(2025, 1, 1))
    spy = Spy()
    with pytest.raises(TestYearError):
        skew.measure(era5, pd.concat([gfs, extra], ignore_index=True), fit=spy)
    assert spy.trained == []


def test_a_blank_forecast_is_refused() -> None:
    era5, gfs = tables()

    def blank(_train: pd.DataFrame) -> skew.Predict:
        return lambda valid: pd.Series(np.nan, index=valid.index)

    with pytest.raises(ReportableError, match="forecast_missing"):
        skew.measure(era5, gfs, fit=blank)


@pytest.mark.parametrize("blank", ["a_era5", "a_gfs", "b_gfs"])
def test_each_forecast_left_blank_alone_is_refused_by_its_name_and_fold(blank: str) -> None:
    """Fits alternate A, B per fold; A forecasts ERA5 inputs, then GFS ones (#316)."""
    era5, gfs = tables()
    spy = Spy()

    def fit(train: pd.DataFrame) -> skew.Predict:
        is_a = len(spy.trained) % 2 == 0
        inner = spy(train)

        def predict(valid: pd.DataFrame) -> pd.Series:
            out = inner(valid)
            on_era5 = bool((valid["temp_mean"] == ERA5_TEMP).all())
            name = ("a_era5" if on_era5 else "a_gfs") if is_a else "b_gfs"
            if name == blank:
                out.iloc[0] = np.nan
            return out

        return predict

    message = f"forecast_missing: {blank}, fold 2024-07, 1 row(s)"
    with pytest.raises(MissingForecastError, match=f"^{re.escape(message)}$"):
        skew.measure(era5, gfs, fit=fit)


def by_row(_train: pd.DataFrame) -> skew.Predict:
    """A stand-in whose forecast differs row to row (each row's D-1 mean plus its weather)."""
    return lambda valid: valid["pm_mean_d1"] + valid["temp_mean"]


def test_a_forecast_is_matched_to_its_exam_row_by_index_not_position() -> None:
    """A model answering in another row order scores exactly the same (#316)."""
    era5, gfs = tables()
    forward = skew.measure(era5, gfs, fit=by_row)

    def backward(train: pd.DataFrame) -> skew.Predict:
        predict = by_row(train)
        return lambda valid: predict(valid).iloc[::-1]

    pd.testing.assert_frame_equal(skew.measure(era5, gfs, fit=backward), forward)


def test_a_forecast_missing_a_row_is_refused_as_blank() -> None:
    era5, gfs = tables()

    def short(train: pd.DataFrame) -> skew.Predict:
        predict = by_row(train)
        return lambda valid: predict(valid).iloc[1:]

    message = "forecast_missing: a_era5, fold 2024-07, 1 row(s)"
    with pytest.raises(MissingForecastError, match=f"^{re.escape(message)}$"):
        skew.measure(era5, gfs, fit=short)


def fake_results() -> pd.DataFrame:
    """Two folds, worked by hand: A on GFS is 0.5 and 1.5 worse than on ERA5; B 1.0 and 0.5.

    B's gaps give mean 0.75 and standard error 0.25 (sd 0.354 / sqrt 2): unequal, so a
    summary that swapped them would fail.
    """
    maes = {
        "2024-07": {"persistence": 4.0, "a_era5": 2.0, "a_gfs": 2.5, "b_gfs": 3.5},
        "2024-08": {"persistence": 5.0, "a_era5": 3.0, "a_gfs": 4.5, "b_gfs": 5.0},
    }
    return pd.DataFrame(
        [
            {"fold": f, "forecast": name, "n": 10, "mae": mae, "rmse": mae, "skill": 0.0}
            for f, by in maes.items()
            for name, mae in by.items()
        ]
    )


def test_the_summary_gives_each_forecasts_mean_and_both_paired_gaps() -> None:
    out = skew.summarise(fake_results())
    assert out["setting"] == dict(skew.SETTING)
    assert out["mae"]["a_era5"] == {"mean": 2.5, "se": pytest.approx(0.5)}
    gap = out["weather_forecast_vs_observed_mae_gap"]
    assert gap["mean"] == pytest.approx(1.0)
    assert gap["se"] == pytest.approx(0.5)
    trained = out["forecast_trained_vs_main_mae_gap"]
    assert trained["mean"] == pytest.approx(0.75)
    assert trained["se"] == pytest.approx(0.25)
    assert out["folds"] == fake_results().to_dict("records")


def test_a_worse_forecast_weather_gives_a_positive_gap() -> None:
    era5, gfs = tables()
    results = skew.measure(era5, gfs, fit=Spy())
    out = skew.summarise(results)
    assert out["weather_forecast_vs_observed_mae_gap"]["mean"] > 0
    assert math.isfinite(out["weather_forecast_vs_observed_mae_gap"]["se"])


def test_the_real_model_fits_and_forecasts_every_exam_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One thread a fit, as the other model tests: every CPU per fit fights the workers (#184)."""
    monkeypatch.setattr(tuning, "xgb", partial(models.xgb, n_jobs=1))
    assert tuning.xgb_at(skew.SETTING).named_steps["model"].n_jobs == 1
    era5, gfs = tables(first=date(2024, 3, 1))
    results = skew.measure(era5, gfs, fit=skew.xgb_fit)
    assert len(results) == 4 * len(skew.month_folds())
    assert results["mae"].notna().all()


WEATHER_MD = """# Weather skew in six monthly folds (D-077)

A on GFS minus A on ERA5: 1.000 ± 0.500 (SE). B minus A on GFS: 0.750 ± 0.250.

| Fold | persistence | a_era5 | a_gfs | b_gfs |
| --- | ---: | ---: | ---: | ---: |
| 2024-07 | 4.000 | 2.000 | 2.500 | 3.500 |
| 2024-08 | 5.000 | 3.000 | 4.500 | 5.000 |
"""


def test_the_report_is_the_summary_as_json_and_a_table_with_lf_ends(tmp_path: Path) -> None:
    summary = skew.summarise(fake_results())
    paths = skew.save_report(summary, tmp_path / "skew" / "nested")
    assert [p.name for p in paths] == ["weather.json", "weather.md"]
    raw_json, raw_md = (p.read_bytes() for p in paths)
    assert json.loads(raw_json) == summary
    assert raw_json.endswith(b"}\n")
    assert raw_md.decode("utf-8") == WEATHER_MD
    assert b"\r" not in raw_json + raw_md


def test_the_report_can_be_written_again_and_takes_dates(tmp_path: Path) -> None:
    summary = skew.summarise(fake_results()) | {"first_exam_day": date(2024, 7, 1)}
    skew.save_report(summary, tmp_path)
    paths = skew.save_report(summary, tmp_path)
    assert json.loads(paths[0].read_bytes())["first_exam_day"] == "2024-07-01"


def test_the_harness_must_reproduce_the_main_cvs_2024_mae(monkeypatch: pytest.MonkeyPatch) -> None:
    """A model forecasting 1 scores the mean of |1 - label| over 2024's rows, and no 2025 row.

    It trains on A's rows to 2023-12-30; the match must hold to 1e-9, tighter than numpy's
    default tolerance.
    """
    trained: list[pd.DataFrame] = []

    def one(train: pd.DataFrame) -> skew.Predict:
        trained.append(train)
        return lambda frame: pd.Series(1.0, index=frame.index)

    monkeypatch.setattr(skew, "xgb_fit", one)
    era5, _ = tables(last=date(2025, 1, 31))
    era5.loc[era5["target_day"] >= date(2025, 1, 1), "label"] = 1000.0
    in_2024 = era5["target_day"].between(date(2024, 1, 1), date(2024, 12, 31))
    expected = float((1.0 - era5.loc[in_2024, "label"]).abs().mean())
    assert skew.reproduce_cv_2024(era5, expected) == pytest.approx(expected, abs=1e-12)
    assert trained[0]["target_day"].max() == date(2023, 12, 30)
    for off in (1e-6, 5e-9):
        with pytest.raises(
            ReportableError, match=r"^the harness does not reproduce T19's 2024 XGBoost MAE$"
        ):
            skew.reproduce_cv_2024(era5, expected + off)

"""The CV harness (#22, T16; D-009, D-010, D-065).

Each fold's forecasts are scored on its exam rows: a valid label and a persistence forecast (a
valid D-1). Every forecast is scored on exactly those rows; one that leaves any of them blank is
refused. The CAMS table also needs a CAMS mean. The harness's numbers are first checked against
ones worked out by hand.
"""

from datetime import date

import numpy as np
import pandas as pd
import pytest

from airwatch.errors import ReportableError
from airwatch.training.baselines import persistence
from airwatch.training.cv import (
    RESULT_COLUMNS,
    MissingForecastError,
    cross_validate,
    cross_validate_also_on,
    cross_validate_keeping_forecasts,
    exam_mask,
    fold_means,
    rescore,
    score,
)
from airwatch.training.split import TestYearError

A, B = "040130019", "040131003"


def table(rows: list[tuple[str, date, float, float]]) -> pd.DataFrame:
    """(monitor, target day, label, D-1 mean); NaN marks a blank."""
    return pd.DataFrame(rows, columns=["site_id", "target_day", "label", "pm_mean_d1"])


HAND = table(
    [
        (A, date(2018, 6, 1), 9.0, 8.0),
        (A, date(2019, 1, 1), 10.0, 12.0),
        (A, date(2019, 1, 2), 20.0, 15.0),
        (B, date(2019, 1, 1), 30.0, 30.0),
        (B, date(2019, 1, 2), 40.0, 50.0),
        (B, date(2019, 1, 3), np.nan, 41.0),
        (B, date(2019, 1, 4), 45.0, np.nan),
    ]
)


def test_it_reproduces_a_persistence_mae_worked_out_by_hand() -> None:
    """The 2019 fold's exam rows are the four with a label and a D-1 mean.

    Errors |10-12|, |20-15|, |30-30|, |40-50| are 2, 5, 0 and 10: MAE 17 / 4 = 4.25, RMSE
    sqrt((4 + 25 + 0 + 100) / 4) = sqrt(32.25). The row without a label and the row without a
    D-1 mean are left out.
    """
    out = cross_validate(HAND, {"persistence": persistence})
    row = out[out["fold"] == 2019].iloc[0]
    assert row["n"] == 4
    assert row["mae"] == 4.25
    assert row["rmse"] == pytest.approx(np.sqrt(32.25))
    assert row["skill"] == 0.0


def test_results_have_one_row_per_fold_and_forecast_with_rows() -> None:
    out = cross_validate(HAND, {"persistence": persistence, "zero": zero})
    assert list(out.columns) == list(RESULT_COLUMNS)
    assert list(zip(out["fold"], out["forecast"], strict=True)) == [
        (2019, "persistence"),
        (2019, "zero"),
    ]


def zero(_train: pd.DataFrame, valid: pd.DataFrame) -> pd.Series:
    return pd.Series(0.0, index=valid.index)


def test_skill_is_against_persistence_on_the_same_rows() -> None:
    out = cross_validate(HAND, {"persistence": persistence, "zero": zero})
    z = out[out["forecast"] == "zero"].iloc[0]
    assert z["mae"] == 25.0
    assert z["skill"] == pytest.approx(1 - 25.0 / 4.25)


def test_skill_works_when_persistence_is_off_by_under_one() -> None:
    """Killed mutmut survivor (#22): a persistence MAE of 0.5 still gives a skill score."""
    rows = table([(A, date(2019, 1, 1), 10.0, 10.5), (A, date(2019, 1, 2), 20.0, 19.5)])
    out = cross_validate(rows, {"persistence": persistence, "zero": zero})
    assert out["skill"].tolist() == [0.0, 1 - 15.0 / 0.5]


def test_no_exam_rows_give_an_empty_result_with_its_columns() -> None:
    rows = table([(A, date(2019, 1, 1), np.nan, 1.0)])
    out = cross_validate(rows, {"persistence": persistence})
    assert out.empty
    assert list(out.columns) == list(RESULT_COLUMNS)


def test_exam_rows_need_a_label_and_a_d1_mean() -> None:
    assert list(exam_mask(HAND)) == [True, True, True, True, True, False, False]


def test_a_forecast_blank_on_an_exam_row_is_refused() -> None:
    def gappy(_train: pd.DataFrame, valid: pd.DataFrame) -> pd.Series:
        out = pd.Series(1.0, index=valid.index)
        out.iloc[0] = np.nan
        return out

    with pytest.raises(MissingForecastError, match=r"^forecast_missing: gappy, fold 2019, 1 row"):
        cross_validate(HAND, {"persistence": persistence, "gappy": gappy})
    assert issubclass(MissingForecastError, ReportableError)


def test_a_forecast_of_the_wrong_length_is_refused() -> None:
    def short(_train: pd.DataFrame, valid: pd.DataFrame) -> pd.Series:
        return pd.Series(1.0, index=valid.index[:-1])

    with pytest.raises(MissingForecastError, match=r"^forecast_missing: short, fold 2019"):
        cross_validate(HAND, {"persistence": persistence, "short": short})


def test_a_forecaster_sees_only_its_folds_training_rows_with_labels() -> None:
    seen: list[tuple[date, date, int]] = []

    def spy(train: pd.DataFrame, valid: pd.DataFrame) -> pd.Series:
        seen.append((train["target_day"].max(), valid["target_day"].min(), len(train)))
        assert train["label"].notna().all()
        return pd.Series(1.0, index=valid.index)

    rows = table(
        [
            (A, date(2018, 12, 30), 1.0, 1.0),
            (A, date(2018, 12, 31), 2.0, 2.0),
            (A, date(2018, 12, 29), np.nan, 2.0),
            (A, date(2019, 1, 1), 3.0, 3.0),
            (A, date(2020, 1, 1), 4.0, 4.0),
        ]
    )
    cross_validate(rows, {"persistence": persistence, "spy": spy})
    assert seen[0] == (date(2018, 12, 30), date(2019, 1, 1), 1)
    assert seen[1] == (date(2019, 1, 1), date(2020, 1, 1), 3)
    assert len(seen) == 2


def test_required_columns_narrow_the_exam_rows() -> None:
    rows = HAND.assign(cams_mean=[np.nan, 11.0, np.nan, 29.0, 41.0, 5.0, 5.0])
    out = cross_validate(rows, {"persistence": persistence}, require=("cams_mean",))
    assert out["n"].tolist() == [3]
    assert out["mae"].tolist() == [4.0]


def test_a_fold_without_exam_rows_is_left_out() -> None:
    rows = table([(A, date(2019, 1, 1), 1.0, 1.0), (A, date(2021, 1, 1), 2.0, 3.0)])
    out = cross_validate(rows, {"persistence": persistence})
    assert out["fold"].tolist() == [2019, 2021]


def test_a_2025_row_never_reaches_a_forecaster() -> None:
    calls = []

    def spy(_train: pd.DataFrame, valid: pd.DataFrame) -> pd.Series:
        calls.append(1)
        return pd.Series(1.0, index=valid.index)

    rows = pd.concat([HAND, table([(A, date(2025, 1, 1), 1.0, 1.0)])], ignore_index=True)
    with pytest.raises(TestYearError, match=r"^outside_dev_period:"):
        cross_validate(rows, {"persistence": persistence, "spy": spy})
    assert calls == []


def test_persistence_must_be_among_the_forecasts() -> None:
    with pytest.raises(ValueError, match=r"^the forecasts must include persistence"):
        cross_validate(HAND, {"zero": zero})


@pytest.mark.parametrize(
    ("y", "yhat", "usg_days", "recall"),
    [
        ([40.0, 10.0], [36.0, 50.0], 1, 1.0),
        ([40.0, 50.0], [30.0, 36.0], 2, 0.5),
        ([35.4, 35.5], [0.0, 0.0], 1, 0.0),
    ],
)
def test_recall_counts_days_rated_usg_or_worse(
    y: list[float], yhat: list[float], usg_days: int, recall: float
) -> None:
    got = score(np.array(y), np.array(yhat), np.array(y))
    assert got["usg_days"] == usg_days
    assert got["usg_recall"] == recall


def test_recall_without_usg_days_is_blank() -> None:
    got = score(np.array([5.0, 6.0]), np.array([40.0, 6.0]), np.array([5.0, 6.0]))
    assert got["usg_days"] == 0
    assert np.isnan(got["usg_recall"])


def test_the_fold_means_average_each_forecasts_folds_with_equal_weight() -> None:
    results = pd.DataFrame(
        {
            "fold": [2019, 2019, 2020, 2020],
            "forecast": ["persistence", "cams", "persistence", "cams"],
            "n": [10, 10, 1000, 1000],
            "mae": [2.0, 4.0, 4.0, 4.0],
            "rmse": [3.0, 5.0, 5.0, 5.0],
            "skill": [0.0, -1.0, 0.0, 0.0],
            "usg_days": [1, 1, 0, 0],
            "usg_recall": [1.0, 0.0, np.nan, np.nan],
        }
    )
    means = fold_means(results)
    assert list(means.index) == ["persistence", "cams"]
    assert means.loc["persistence", "mae"] == 3.0
    assert means.loc["cams", "mae"] == 4.0
    assert means.loc["cams", "folds"] == 2
    assert means.loc["cams", "n"] == 1010
    assert means.loc["cams", "usg_recall"] == 0.0


CAMS = HAND.assign(cams_mean=[np.nan, 11.0, np.nan, 29.0, 41.0, 5.0, 5.0])


def cams(_train: pd.DataFrame, valid: pd.DataFrame) -> pd.Series:
    return valid["cams_mean"]


def level(train: pd.DataFrame, valid: pd.DataFrame) -> pd.Series:
    return pd.Series(float(train["label"].mean()), index=valid.index)


def test_the_subset_scores_are_what_a_separate_run_on_those_rows_gives() -> None:
    """The known-number check for D-065's CAMS table: one fit, scored twice, equals two runs."""
    main, subset = cross_validate_also_on(
        CAMS,
        {"persistence": persistence, "level": level},
        subset=("cams_mean",),
        extra={"cams": cams},
    )
    separate = cross_validate(
        CAMS, {"persistence": persistence, "level": level, "cams": cams}, require=("cams_mean",)
    )
    pd.testing.assert_frame_equal(subset, separate)
    pd.testing.assert_frame_equal(
        main, cross_validate(CAMS, {"persistence": persistence, "level": level})
    )
    assert subset["n"].tolist() == [3, 3, 3]
    assert subset["forecast"].tolist() == ["persistence", "level", "cams"]


def test_each_forecaster_is_fitted_once_per_fold() -> None:
    calls: list[int] = []

    def counted(train: pd.DataFrame, valid: pd.DataFrame) -> pd.Series:
        calls.append(len(valid))
        return level(train, valid)

    cross_validate_also_on(
        CAMS, {"persistence": persistence, "counted": counted}, subset=("cams_mean",), extra={}
    )
    assert calls == [4]


def test_an_extra_forecaster_sees_only_the_subset_rows() -> None:
    seen: list[int] = []

    def spy(train: pd.DataFrame, valid: pd.DataFrame) -> pd.Series:
        seen.append(len(valid))
        assert valid["cams_mean"].notna().all()
        assert train["target_day"].tolist() == [date(2018, 6, 1)]
        return cams(train, valid)

    main, _ = cross_validate_also_on(
        CAMS, {"persistence": persistence}, subset=("cams_mean",), extra={"spy": spy}
    )
    assert seen == [3]
    assert "spy" not in set(main["forecast"])


def test_a_fold_without_subset_rows_is_left_out_of_the_subset_table() -> None:
    rows = table([(A, date(2019, 1, 1), 1.0, 1.0), (A, date(2021, 1, 1), 2.0, 3.0)])
    rows = rows.assign(cams_mean=[np.nan, 4.0])
    main, subset = cross_validate_also_on(
        rows, {"persistence": persistence}, subset=("cams_mean",), extra={"cams": cams}
    )
    assert main["fold"].tolist() == [2019, 2021]
    assert subset["fold"].tolist() == [2021, 2021]
    assert subset["mae"].tolist() == [1.0, 2.0]


def test_an_extra_forecaster_blank_on_a_subset_row_is_refused() -> None:
    def gappy(_train: pd.DataFrame, valid: pd.DataFrame) -> pd.Series:
        return pd.Series(np.nan, index=valid.index)

    with pytest.raises(
        MissingForecastError, match=r"^forecast_missing: gappy, fold 2019, 3 row\(s\) blank$"
    ):
        cross_validate_also_on(
            CAMS, {"persistence": persistence}, subset=("cams_mean",), extra={"gappy": gappy}
        )


def test_the_subset_needs_a_column() -> None:
    with pytest.raises(ValueError, match=r"^name the subset's columns$"):
        cross_validate_also_on(CAMS, {"persistence": persistence}, subset=(), extra={})


def test_no_subset_rows_give_an_empty_subset_table_with_its_columns() -> None:
    main, subset = cross_validate_also_on(
        HAND.assign(cams_mean=np.nan),
        {"persistence": persistence},
        subset=("cams_mean",),
        extra={"cams": cams},
    )
    assert len(main) == 1
    assert subset.empty
    assert list(subset.columns) == list(RESULT_COLUMNS)


FOLDS = pd.concat(
    [
        CAMS,
        table(
            [
                (A, date(2021, 3, 1), 12.0, 10.0),
                (B, date(2021, 3, 1), 8.0, 9.0),
                (A, date(2023, 5, 1), 30.0, 25.0),
                (B, date(2023, 5, 1), 60.0, 20.0),
            ]
        ).assign(cams_mean=[13.0, np.nan, 28.0, 70.0]),
    ],
    ignore_index=True,
)


def _kept(rows: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    return cross_validate_keeping_forecasts(
        rows,
        {"persistence": persistence, "level": level},
        subset=("cams_mean",),
        extra={"cams": cams},
    )


def test_the_kept_forecasts_are_the_ones_scored_worked_out_by_hand() -> None:
    """#201: 2019's exam rows, level's training mean 9.0, CAMS only where it has a mean."""
    *_, forecasts = _kept(CAMS)
    expected = pd.DataFrame(
        {
            "fold": [2019] * 4,
            "site_id": [A, A, B, B],
            "target_day": [date(2019, 1, 1), date(2019, 1, 2), date(2019, 1, 1), date(2019, 1, 2)],
            "label": [10.0, 20.0, 30.0, 40.0],
            "persistence": [12.0, 15.0, 30.0, 50.0],
            "level": [9.0] * 4,
            "cams": [11.0, np.nan, 29.0, 41.0],
            "in_subset": [True, False, True, True],
        }
    )
    pd.testing.assert_frame_equal(forecasts, expected)


def test_keeping_the_forecasts_changes_no_score() -> None:
    main, subset, _ = _kept(FOLDS)
    expected = cross_validate_also_on(
        FOLDS,
        {"persistence": persistence, "level": level},
        subset=("cams_mean",),
        extra={"cams": cams},
    )
    pd.testing.assert_frame_equal(main, expected[0])
    pd.testing.assert_frame_equal(subset, expected[1])


def test_rescoring_the_kept_forecasts_reproduces_every_score_exactly() -> None:
    """The known-number check: three folds, each with subset rows, scored again from the table."""
    main, subset, forecasts = _kept(FOLDS)
    assert sorted(set(subset["fold"])) == [2019, 2021, 2023]
    again = rescore(forecasts, ("persistence", "level"), extra=("cams",))
    pd.testing.assert_frame_equal(again[0], main)
    pd.testing.assert_frame_equal(again[1], subset)


def test_a_rescore_on_rows_with_no_subset_gives_an_empty_subset_table() -> None:
    main, subset, forecasts = cross_validate_keeping_forecasts(HAND, {"persistence": persistence})
    assert forecasts["in_subset"].dtype == bool
    assert not forecasts["in_subset"].any()
    again = rescore(forecasts, ("persistence",))
    pd.testing.assert_frame_equal(again[0], main)
    assert again[1].empty
    assert list(again[1].columns) == list(RESULT_COLUMNS)
    assert subset.empty


def test_no_exam_rows_keep_an_empty_forecast_table_with_its_columns() -> None:
    *_, forecasts = _kept(CAMS.assign(label=np.nan))
    assert forecasts.empty
    assert list(forecasts.columns) == [
        "fold",
        "site_id",
        "target_day",
        "label",
        "persistence",
        "level",
        "cams",
        "in_subset",
    ]


def test_rescoring_an_empty_kept_table_gives_both_tables_with_their_columns() -> None:
    *_, forecasts = _kept(CAMS.assign(label=np.nan))
    main, subset = rescore(forecasts, ("persistence", "level"), extra=("cams",))
    assert main.empty
    assert subset.empty
    assert list(main.columns) == list(RESULT_COLUMNS)
    assert list(subset.columns) == list(RESULT_COLUMNS)


@pytest.mark.parametrize("name", ["fold", "site_id", "target_day", "label", "in_subset"])
def test_a_forecast_named_like_a_kept_column_is_refused(name: str) -> None:
    with pytest.raises(ValueError, match=rf"^a forecast can't be named {name}$"):
        cross_validate_keeping_forecasts(CAMS, {"persistence": persistence, name: level})
    with pytest.raises(ValueError, match=rf"^a forecast can't be named {name}$"):
        cross_validate_keeping_forecasts(
            CAMS, {"persistence": persistence}, subset=("cams_mean",), extra={name: cams}
        )


def test_an_extra_named_like_a_forecaster_is_refused() -> None:
    with pytest.raises(ValueError, match=r"^level is both a forecast and an extra$"):
        cross_validate_keeping_forecasts(
            CAMS,
            {"persistence": persistence, "level": level},
            subset=("cams_mean",),
            extra={"level": cams},
        )

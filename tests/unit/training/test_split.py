"""The CV folds and the 2025 guard (#22, T16; D-008, D-065).

Rolling origin, expanding window: one validation year per fold, 2019 to 2024. Each fold trains
from 2009-01-01 to the 30 December before its year, skips 31 December (the 1-day gap, D-065),
and validates on the whole year. No 2025 target day may reach the split or CV code.
"""

from datetime import date

import pandas as pd
import pytest

from airwatch.errors import ReportableError
from airwatch.training.split import Fold, TestYearError, fold_masks, folds, require_dev

PINNED = [
    Fold(2019, date(2009, 1, 1), date(2018, 12, 30), date(2019, 1, 1), date(2019, 12, 31)),
    Fold(2020, date(2009, 1, 1), date(2019, 12, 30), date(2020, 1, 1), date(2020, 12, 31)),
    Fold(2021, date(2009, 1, 1), date(2020, 12, 30), date(2021, 1, 1), date(2021, 12, 31)),
    Fold(2022, date(2009, 1, 1), date(2021, 12, 30), date(2022, 1, 1), date(2022, 12, 31)),
    Fold(2023, date(2009, 1, 1), date(2022, 12, 30), date(2023, 1, 1), date(2023, 12, 31)),
    Fold(2024, date(2009, 1, 1), date(2023, 12, 30), date(2024, 1, 1), date(2024, 12, 31)),
]


def days(first: str, last: str) -> pd.DataFrame:
    return pd.DataFrame({"target_day": pd.date_range(first, last, freq="D").date})


def test_the_six_folds_are_pinned() -> None:
    assert folds() == PINNED


def test_each_fold_skips_exactly_the_day_before_its_year() -> None:
    table = days("2009-01-01", "2024-12-31")
    for fold in folds():
        train, valid = fold_masks(table, fold)
        skipped = table["target_day"][~train & ~valid & (table["target_day"] <= fold.valid_last)]
        assert list(skipped) == [date(fold.year - 1, 12, 31)]
        assert not (train & valid).any()


def test_a_fold_trains_only_on_earlier_days_and_validates_its_whole_year() -> None:
    table = days("2009-01-01", "2024-12-31")
    fold = PINNED[1]
    train, valid = fold_masks(table, fold)
    assert table["target_day"][train].min() == date(2009, 1, 1)
    assert table["target_day"][train].max() == date(2019, 12, 30)
    assert list(table["target_day"][valid]) == list(pd.date_range("2020-01-01", "2020-12-31").date)


def test_later_years_are_in_neither_side() -> None:
    table = days("2009-01-01", "2024-12-31")
    train, valid = fold_masks(table, PINNED[0])
    assert table["target_day"][train | valid].max() == date(2019, 12, 31)


@pytest.mark.parametrize("bad", [date(2025, 1, 1), date(2025, 12, 31), date(2008, 12, 31)])
def test_a_day_outside_the_development_period_is_refused(bad: date) -> None:
    table = pd.concat([days("2024-12-30", "2024-12-31"), pd.DataFrame({"target_day": [bad]})])
    with pytest.raises(TestYearError, match=r"^outside_dev_period: 1 target day\(s\)"):
        require_dev(table["target_day"])
    with pytest.raises(TestYearError, match=r"^outside_dev_period:"):
        fold_masks(table, PINNED[-1])


def test_the_whole_development_period_is_allowed() -> None:
    require_dev(days("2009-01-01", "2024-12-31")["target_day"])


def test_timestamps_are_checked_by_their_day() -> None:
    stamps = pd.Series(pd.to_datetime(["2024-12-31", "2025-01-01"]))
    with pytest.raises(TestYearError, match=r"^outside_dev_period: 1 target day\(s\)"):
        require_dev(stamps)


def test_the_guard_is_reportable_and_names_no_date() -> None:
    assert issubclass(TestYearError, ReportableError)
    with pytest.raises(TestYearError) as caught:
        require_dev(pd.Series([date(2025, 6, 1)]))
    assert "2025" not in str(caught.value)

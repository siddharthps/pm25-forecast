"""The CV folds (#22, T16; D-008, D-065) and the guard that keeps 2025 out of training and CV.

Rolling origin with an expanding window: one validation year per fold, 2019 to 2024. A fold
trains on target days from 2009-01-01 to 30 December before its year, skips 31 December (the
1-day gap), and validates on its whole year. Every entry point refuses a target day outside the
development period, so the 2025 test year can't reach training or CV (D-008).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import TYPE_CHECKING

import pandas as pd

from airwatch.errors import ReportableError
from airwatch.features.history import DEV_FIRST, DEV_LAST

if TYPE_CHECKING:
    from collections.abc import Iterable

__all__ = [
    "DEV_FIRST",
    "DEV_LAST",
    "VALIDATION_YEARS",
    "Fold",
    "TestYearError",
    "fold_masks",
    "folds",
    "outer_fold",
    "require_dev",
]

VALIDATION_YEARS = range(2019, 2025)
GAP_DAYS = 1


class TestYearError(ReportableError):
    """A target day outside 2009-2024 reached training or CV code (D-008)."""

    __test__ = False


@dataclass(frozen=True)
class Fold:
    """One validation year and the training days before it."""

    year: int
    train_first: date
    train_last: date
    valid_first: date
    valid_last: date


def outer_fold(year: int) -> Fold:
    """The outer fold for `year`: every day from DEV_FIRST to the gap day before it trains."""
    valid_first = date(year, 1, 1)
    return Fold(
        year=year,
        train_first=DEV_FIRST,
        train_last=valid_first - timedelta(days=GAP_DAYS + 1),
        valid_first=valid_first,
        valid_last=date(year, 12, 31),
    )


def folds() -> list[Fold]:
    """The six folds, 2019 to 2024, in order."""
    return [outer_fold(year) for year in VALIDATION_YEARS]


def _as_days(days: Iterable[object]) -> pd.Series:
    return pd.Series(pd.to_datetime(pd.Series(list(days))).dt.date)


def require_dev(days: Iterable[object]) -> None:
    """Refuse any target day outside the development period (D-008)."""
    as_days = _as_days(days)
    outside = int(((as_days < DEV_FIRST) | (as_days > DEV_LAST)).sum())
    if outside:
        raise TestYearError(
            f"outside_dev_period: {outside} target day(s) before {DEV_FIRST.isoformat()} "
            f"or after {DEV_LAST.isoformat()}"
        )


def fold_masks(table: pd.DataFrame, fold: Fold) -> tuple[pd.Series, pd.Series]:
    """Which rows of `table` train and which validate in `fold`, by `target_day`."""
    require_dev(table["target_day"])
    day = _as_days(table["target_day"])
    day.index = table.index
    train = (day >= fold.train_first) & (day <= fold.train_last)
    valid = (day >= fold.valid_first) & (day <= fold.valid_last)
    return train, valid

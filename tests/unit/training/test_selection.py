"""The spread of a CV score (#24, T18; D-010, D-073).

A model's CV score is its mean MAE over the folds; its standard error is the folds' sample
standard deviation over the square root of their number. D-010's tie between two models uses
the paired version (D-073): the same arithmetic on their fold-by-fold differences, so a year
that's hard for every model doesn't count as doubt about which one is better.
"""

import math

import pandas as pd
import pytest

from airwatch.training.selection import mean_se, paired

A = pd.Series([2.1, 2.4, 3.9, 2.2, 2.0, 2.6], index=range(2019, 2025))


def test_mean_se_is_the_mean_and_the_sample_sd_over_root_n() -> None:
    mean, se = mean_se(A)
    assert mean == pytest.approx(15.2 / 6)
    sd = math.sqrt(sum((x - 15.2 / 6) ** 2 for x in A) / 5)
    assert se == pytest.approx(sd / math.sqrt(6))
    assert se == pytest.approx(0.28713, abs=5e-6)


def test_two_folds_are_enough() -> None:
    assert mean_se(pd.Series([1.0, 3.0])) == pytest.approx((2.0, 1.0))


def test_mean_se_needs_two_folds() -> None:
    with pytest.raises(ValueError, match="at least two folds, got 1"):
        mean_se(A.iloc[:1])


def test_a_model_worse_by_the_same_amount_every_year_is_no_tie() -> None:
    """D-073's example: per-model SE (0.29) would call a 0.15 gap a tie; paired, it's certain."""
    b = A + 0.15
    diff, se = paired(b, A)
    assert diff == pytest.approx(0.15)
    assert se == pytest.approx(0.0, abs=1e-12)
    assert mean_se(A)[1] > diff


def test_paired_is_the_simpler_minus_the_best_fold_by_fold() -> None:
    b = pd.Series([2.0, 2.6, 3.8, 2.5, 2.1, 2.6], index=range(2019, 2025))
    diff, se = paired(b, A)
    assert (diff, se) == pytest.approx(mean_se(b - A))
    assert diff == pytest.approx(0.4 / 6)
    assert paired(A, b)[0] == pytest.approx(-diff)


def test_paired_matches_folds_by_year_not_by_position() -> None:
    shuffled = A.iloc[::-1] + 0.15
    assert paired(shuffled, A) == pytest.approx((0.15, 0.0))


def test_paired_refuses_models_scored_on_different_folds() -> None:
    with pytest.raises(ValueError, match=r"different folds: \[2019\] against \[\]"):
        paired(A, A.iloc[1:])

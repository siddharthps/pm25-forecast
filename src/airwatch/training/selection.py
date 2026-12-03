"""The spread of a CV score, and D-010's tie between two models (#24, T18; D-010, D-073).

`mean_se` describes one model: its mean MAE over the folds and the standard error of that mean.
`paired` is what D-010's tie uses (D-073): the mean fold-by-fold difference between two models
scored on the same folds, and the standard error of that difference.
"""

from __future__ import annotations

import math

import pandas as pd

__all__ = ["MIN_FOLDS", "mean_se", "paired"]

MIN_FOLDS = 2


def mean_se(values: pd.Series) -> tuple[float, float]:
    """The mean and its standard error: the sample standard deviation over the root of n."""
    n = len(values)
    if n < MIN_FOLDS:
        raise ValueError(f"a standard error needs at least two folds, got {n}")
    return float(values.mean()), float(values.std(ddof=1)) / math.sqrt(n)


def paired(simpler: pd.Series, best: pd.Series) -> tuple[float, float]:
    """Mean and standard error of `simpler - best`, fold by fold, matched on the fold's year."""
    only_simpler = sorted(set(simpler.index) - set(best.index))
    only_best = sorted(set(best.index) - set(simpler.index))
    if only_simpler or only_best:
        raise ValueError(f"different folds: {only_simpler} against {only_best}")
    return mean_se(simpler - best.reindex(simpler.index))

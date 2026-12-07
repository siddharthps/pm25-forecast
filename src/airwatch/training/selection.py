"""D-010's headline rule (#29, T23; D-010, D-073, D-081), and the spread of a CV score (#24).

`mean_se` describes one model: its mean MAE over the folds and the standard error of that mean.
`paired` is what D-010's tie uses (D-073): the mean fold-by-fold difference between two models
scored on the same folds, and the standard error of that difference.

`select` applies the whole rule to the six variants' yearly CV MAEs, with no override: B has the
lowest mean; every model strictly simpler than B that ties it (paired difference at most its
standard error) is a candidate; with none, B wins; otherwise the candidates of the lowest rank
are kept and the lower mean among them wins (D-081), D-010's listed order breaking an exact
tie of means.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass

import pandas as pd

__all__ = ["MIN_FOLDS", "SIMPLICITY", "Choice", "mean_se", "paired", "select"]

MIN_FOLDS = 2
SIMPLICITY: Mapping[str, int] = {
    "ridge": 0,
    "forest": 1,
    "xgboost": 2,
    "lightgbm": 2,
    "lstm": 3,
    "tcn": 3,
}
LOWEST = "lowest mean CV MAE"


@dataclass(frozen=True)
class Choice:
    """The headline model and why, in words without numbers (they'd be typed into the page)."""

    model: str
    reason: str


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
    return mean_se(simpler - best)


def select(yearly: Mapping[str, pd.Series]) -> Choice:
    """D-010's headline among the six variants, from each one's CV MAE by fold year."""
    missing = sorted(set(SIMPLICITY) - set(yearly))
    if missing:
        raise ValueError(f"missing: {missing}")
    extra = sorted(set(yearly) - set(SIMPLICITY))
    if extra:
        raise ValueError(f"not eligible: {extra}")
    listed = list(SIMPLICITY)
    means = {name: mean_se(yearly[name])[0] for name in listed}

    def order(name: str) -> tuple[float, int]:
        return means[name], listed.index(name)

    best = min(listed, key=order)
    candidates = []
    for name in listed:
        if SIMPLICITY[name] < SIMPLICITY[best]:
            diff, se = paired(yearly[name], yearly[best])
            if diff <= se:
                candidates.append(name)
    if not candidates:
        return Choice(best, LOWEST)
    simplest = min(SIMPLICITY[name] for name in candidates)
    winner = min((n for n in candidates if SIMPLICITY[n] == simplest), key=order)
    return Choice(winner, f"ties {best} within one paired standard error and is simpler")

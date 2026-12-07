"""D-010's selection rule's "must never" properties (#29, D-073, D-081), on generated scores.

The order the models arrive in never changes the choice. A difficulty shared by every model in a
year (a smoke year) never changes it, which is the point of D-073's paired error. A model with the
lowest mean that gets better by the same amount every year stays the winner (one that won by a
tie may not: once it leads, a simpler model can tie it afresh). Scores are multiples of 1/64, so
every sum and difference is exact and no tie is decided by rounding.
"""

from random import Random

import pandas as pd
from hypothesis import assume, given
from hypothesis import strategies as st

from airwatch.training.selection import SIMPLICITY, select

YEARS = range(2019, 2025)
STEP = 64
SCORES = st.lists(st.integers(64, 640), min_size=len(YEARS), max_size=len(YEARS))
TABLES = st.fixed_dictionaries(dict.fromkeys(SIMPLICITY, SCORES))


def _yearly(table: dict[str, list[int]]) -> dict[str, pd.Series]:
    return {
        name: pd.Series([s / STEP for s in scores], index=YEARS) for name, scores in table.items()
    }


@given(TABLES, st.randoms(use_true_random=False))
def test_the_order_of_the_models_never_matters(table: dict[str, list[int]], rng: Random) -> None:
    names = list(table)
    rng.shuffle(names)
    assert select(_yearly({n: table[n] for n in names})) == select(_yearly(table))


@given(TABLES, SCORES)
def test_a_difficulty_shared_by_every_model_never_changes_the_choice(
    table: dict[str, list[int]], shared: list[int]
) -> None:
    harder = {
        n: [s + h for s, h in zip(scores, shared, strict=True)] for n, scores in table.items()
    }
    assert select(_yearly(harder)).model == select(_yearly(table)).model


@given(TABLES, st.integers(1, 64))
def test_a_lowest_mean_winner_that_improves_every_year_stays_the_winner(
    table: dict[str, list[int]], gain: int
) -> None:
    choice = select(_yearly(table))
    assume(choice.reason == "lowest mean CV MAE")
    winner = choice.model
    better = dict(table)
    better[winner] = [s - gain for s in table[winner]]
    assert select(_yearly(better)).model == winner

"""The spread of a CV score (#24, T18; D-010, D-073).

A model's CV score is its mean MAE over the folds; its standard error is the folds' sample
standard deviation over the square root of their number. D-010's tie between two models uses
the paired version (D-073): the same arithmetic on their fold-by-fold differences, so a year
that's hard for every model doesn't count as doubt about which one is better.
"""

import math

import pandas as pd
import pytest

from airwatch.training import selection
from airwatch.training.run_models import MODELS
from airwatch.training.selection import SIMPLICITY, Choice, mean_se, paired, select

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


P = [2.1, 2.4, 3.9, 2.2, 2.0, 2.6]
NOISE = [0.3, -0.3, 0.3, -0.3, 0.3, -0.3]
WORSE = 0.5


def _years(values: list[float]) -> pd.Series:
    return pd.Series(values, index=range(2019, 2025))


def _all(best: str, **near: list[float]) -> dict[str, pd.Series]:
    """`best` scores P; each model in `near` scores P plus its offsets; the rest P + WORSE."""
    out = {name: _years([p + WORSE for p in P]) for name in SIMPLICITY}
    out[best] = _years(P)
    for name, offsets in near.items():
        out[name] = _years([p + o for p, o in zip(P, offsets, strict=True)])
    return out


def _noisy(shift: float) -> list[float]:
    """Mean `shift` above P, with a paired SE (about 0.12) far above shift: a tie."""
    return [n + shift for n in NOISE]


def test_the_simplicity_order_is_d010s() -> None:
    assert SIMPLICITY == {
        "ridge": 0,
        "forest": 1,
        "xgboost": 2,
        "lightgbm": 2,
        "lstm": 3,
        "tcn": 3,
    }
    assert list(SIMPLICITY) == list(MODELS)


def test_the_lowest_mean_wins_when_no_simpler_model_ties() -> None:
    near = {name: [0.1] * 6 for name in ("ridge", "forest", "xgboost", "lightgbm", "tcn")}
    assert select(_all("lstm", **near)) == Choice("lstm", "lowest mean CV MAE")


def test_a_simpler_model_within_one_paired_se_wins() -> None:
    choice = select(_all("lstm", forest=_noisy(0.02)))
    assert choice == Choice("forest", "ties lstm within one paired standard error and is simpler")


def test_the_simplest_candidate_wins_whatever_its_mean() -> None:
    assert select(_all("lstm", ridge=_noisy(0.05), xgboost=_noisy(0.01))).model == "ridge"


def test_of_two_same_rank_candidates_the_lower_mean_wins() -> None:
    """D-081: not D-010's listed order (XGBoost first)."""
    assert select(_all("lstm", xgboost=_noisy(0.04), lightgbm=_noisy(0.01))).model == "lightgbm"
    assert select(_all("lstm", xgboost=_noisy(0.01), lightgbm=_noisy(0.04))).model == "xgboost"


def test_a_same_rank_rival_never_displaces_the_best() -> None:
    choice = select(_all("lightgbm", xgboost=_noisy(0.01)))
    assert choice == Choice("lightgbm", "lowest mean CV MAE")


def test_equal_means_of_the_same_rank_go_by_d010s_listed_order() -> None:
    assert select(_all("lstm", lightgbm=_noisy(0.01), xgboost=_noisy(0.01))).model == "xgboost"


def test_a_gap_equal_to_its_paired_se_is_a_tie(monkeypatch: pytest.MonkeyPatch) -> None:
    """D-073: S ties B when the mean difference is *at most* its standard error."""
    monkeypatch.setattr(selection, "paired", lambda _s, _b: (0.3, 0.3))
    assert select(_all("lstm")).model == "ridge"
    monkeypatch.setattr(selection, "paired", lambda _s, _b: (0.3, 0.29))
    assert select(_all("lstm")).model == "lstm"


def test_a_model_worse_every_year_by_the_same_amount_never_ties() -> None:
    assert select(_all("tcn", ridge=[0.01] * 6)).model == "tcn"


def test_select_refuses_a_missing_model() -> None:
    yearly = _all("lstm")
    del yearly["tcn"]
    with pytest.raises(ValueError, match=r"missing: \['tcn'\]"):
        select(yearly)


def test_select_refuses_a_model_d010_does_not_list() -> None:
    """The D-007 forecasts-only variant measures skew; it is never a headline candidate."""
    yearly = _all("lstm")
    yearly["forecasts_only"] = _years(P)
    with pytest.raises(ValueError, match=r"not eligible: \['forecasts_only'\]"):
        select(yearly)

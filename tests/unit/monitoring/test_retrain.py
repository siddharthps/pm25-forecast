"""The retrain rule (D-013, D-087): the model against persistence on the same monitor-days.

On each scored day: the 30 days ending that day, only days the promoted model issued, the MAE
pooled over the monitor-days scored for both, with at least 20 such days, or the day has no
comparison. Worse is strictly greater. A flag on the 14th compared day in a row that is worse,
once per streak; a day without a comparison neither adds to nor breaks the streak. A day is
judged only once every earlier day is settled (owner's choice, 2026-12-08).
"""

from collections.abc import Iterable
from datetime import date, timedelta
from typing import Any

import pytest

from airwatch.monitoring import retrain

START = date(2027, 1, 1)


def _score(
    day: date,
    model: Iterable[float] = (1.0,),
    persistence: Iterable[float] = (1.0,),
    *,
    method: str = "tcn",
) -> dict[str, Any]:
    """A score whose site i has these absolute errors for the issued forecast and persistence."""
    issued = [{"site_id": f"s{i}", "abs_error_ug_m3": e} for i, e in enumerate(model)]
    kept = [{"site_id": f"s{i}", "abs_error_ug_m3": e} for i, e in enumerate(persistence)]
    return {
        "forecast_date": day.isoformat(),
        "method": method,
        "monitors": issued,
        "persistence": {"monitors": kept},
    }


def _days(first: date, n: int) -> list[date]:
    return [first + timedelta(days=i) for i in range(n)]


def _run(n: int, model: float, persistence: float, first: date = START) -> dict[date, Any]:
    return {d: _score(d, (model,), (persistence,)) for d in _days(first, n)}


def test_fewer_than_20_model_days_is_no_comparison() -> None:
    scores = _run(20, 2.0, 1.0)
    assert retrain.compare(scores, START + timedelta(days=18)) is None
    compared = retrain.compare(scores, START + timedelta(days=19))
    assert compared is not None
    assert (compared.n_days, compared.n_monitor_days) == (20, 20)


def test_the_window_is_the_30_days_ending_that_day() -> None:
    scores = _run(31, 1.0, 1.0)
    scores[START] = _score(START, (100.0,), (1.0,))
    last = START + timedelta(days=30)
    compared = retrain.compare(scores, last)
    assert compared is not None
    assert (compared.n_days, compared.model_mae) == (30, 1.0)
    earlier = retrain.compare(scores, last - timedelta(days=1))
    assert earlier is not None
    assert earlier.model_mae == pytest.approx((100.0 + 29.0) / 30)


def test_an_exact_tie_is_not_worse() -> None:
    compared = retrain.compare(_run(20, 1.5, 1.5), START + timedelta(days=19))
    assert compared is not None
    assert not compared.worse


def test_worse_is_strictly_greater() -> None:
    compared = retrain.compare(_run(20, 1.5000001, 1.5), START + timedelta(days=19))
    assert compared is not None
    assert compared.worse


def test_persistence_issued_days_are_left_out() -> None:
    scores = _run(21, 1.0, 1.0)
    fallback = START + timedelta(days=5)
    scores[fallback] = _score(fallback, (50.0,), (1.0,), method="persistence")
    last = START + timedelta(days=20)
    compared = retrain.compare(scores, last)
    assert compared is not None
    assert (compared.n_days, compared.model_mae) == (20, 1.0)
    del scores[START]
    assert retrain.compare(scores, last) is None


def test_a_persistence_issued_day_has_no_comparison_of_its_own() -> None:
    scores = _run(25, 2.0, 1.0)
    fallback = START + timedelta(days=24)
    scores[fallback] = _score(fallback, (2.0,), (1.0,), method="persistence")
    assert retrain.compare(scores, fallback - timedelta(days=1)) is not None
    assert retrain.compare(scores, fallback) is None


def test_the_mae_is_pooled_over_monitor_days_not_averaged_by_day() -> None:
    scores = _run(19, 1.0, 1.0)
    busy = START + timedelta(days=19)
    scores[busy] = _score(busy, (4.0, 4.0, 4.0), (1.0, 1.0, 1.0))
    compared = retrain.compare(scores, busy)
    assert compared is not None
    assert compared.n_monitor_days == 22
    assert compared.model_mae == pytest.approx((19 * 1.0 + 3 * 4.0) / 22)
    assert compared.persistence_mae == pytest.approx(1.0)


def test_only_monitor_days_scored_for_both_count() -> None:
    scores = _run(20, 1.0, 1.0)
    last = START + timedelta(days=19)
    scores[last] = _score(last, (1.0, 9.0), (1.0,))
    compared = retrain.compare(scores, last)
    assert compared is not None
    assert (compared.n_monitor_days, compared.model_mae) == (20, 1.0)


def test_a_model_day_with_no_monitor_scored_for_both_is_not_a_day() -> None:
    scores = _run(20, 1.0, 1.0)
    scores[START] = _score(START, (1.0,), ())
    assert retrain.compare(scores, START + timedelta(days=19)) is None


def test_a_score_written_before_persistence_was_kept_has_no_pairs() -> None:
    scores = _run(20, 1.0, 1.0)
    del scores[START]["persistence"]
    assert retrain.compare(scores, START + timedelta(days=19)) is None


def _flags(scores: dict[date, Any], through: date | None = None) -> list[retrain.RetrainFlag]:
    return retrain.flags(scores, through or max(scores))


def test_the_14th_worse_day_in_a_row_flags_and_the_15th_does_not() -> None:
    scores = _run(19, 1.0, 1.0) | _run(15, 2.0, 1.0, START + timedelta(days=19))
    first_worse = START + timedelta(days=19)
    compared = [retrain.compare(scores, d) for d in sorted(scores)]
    assert [c is not None and c.worse for c in compared[19:]] == [True] * 15
    assert _flags(scores) == [
        retrain.RetrainFlag(day=first_worse + timedelta(days=13), streak_start=first_worse)
    ]
    assert _flags(scores, first_worse + timedelta(days=12)) == []


def test_a_day_without_a_comparison_neither_adds_nor_breaks_the_streak() -> None:
    scores = _run(19, 1.0, 1.0) | _run(15, 2.0, 1.0, START + timedelta(days=19))
    first_worse = START + timedelta(days=19)
    gap = first_worse + timedelta(days=5)
    scores[gap] = _score(gap, (2.0,), (1.0,), method="persistence")
    [flag] = _flags(scores)
    assert flag == retrain.RetrainFlag(first_worse + timedelta(days=14), first_worse)
    del scores[gap]
    assert _flags(scores)[0].day == first_worse + timedelta(days=14)


def test_a_not_worse_day_ends_the_streak_and_a_new_one_flags_again() -> None:
    """Days 0-32 worse (2 against 1), 33-62 better (1 against 2), 63-91 worse again.

    With w worse and b better days in a full window, the model's pooled error is 2w + b against
    persistence's w + 2b, so a day is worse exactly when w > b. The first streak runs from day 19
    (the first with 20 days) and flags on day 32; it lasts to day 46 (w = 16), and day 47
    (w = b = 15) is a tie, so not worse: the streak ends. Day 77 ties again (15 and 15); day 78
    is the first worse day (w = 16), so the new streak flags on day 91.
    """
    scores = (
        _run(33, 2.0, 1.0)
        | _run(30, 1.0, 2.0, START + timedelta(days=33))
        | _run(29, 2.0, 1.0, START + timedelta(days=63))
    )
    day = {n: START + timedelta(days=n) for n in (19, 32, 46, 47, 77, 78, 91)}
    assert retrain.compare(scores, day[46]).worse  # type: ignore[union-attr]
    assert not retrain.compare(scores, day[47]).worse  # type: ignore[union-attr]
    assert not retrain.compare(scores, day[77]).worse  # type: ignore[union-attr]
    assert retrain.compare(scores, day[78]).worse  # type: ignore[union-attr]
    assert _flags(scores) == [
        retrain.RetrainFlag(day[32], day[19]),
        retrain.RetrainFlag(day[91], day[78]),
    ]


def test_days_after_through_are_never_judged() -> None:
    scores = _run(19, 1.0, 1.0) | _run(14, 2.0, 1.0, START + timedelta(days=19))
    last = max(scores)
    assert _flags(scores, last - timedelta(days=1)) == []
    assert _flags(scores, last) == [retrain.RetrainFlag(last, START + timedelta(days=19))]


@pytest.mark.parametrize(
    ("failed", "expected"),
    [((), 0), ((3,), 4), ((3, 5), 6), ((0,), 1), ((6,), 7)],
)
def test_a_day_is_settled_once_every_earlier_due_day_is(
    failed: tuple[int, ...], expected: int
) -> None:
    """Due days newest first; a failed day holds itself and every later day back."""
    due = [START - timedelta(days=i) for i in range(7)]
    settled = retrain.settled_through(due, [due[i] for i in failed])
    assert settled == START - timedelta(days=expected)


def test_a_score_without_a_method_is_persistences() -> None:
    """Scores written before #233 name no method: they are the persistence launch period's."""
    scores = _run(20, 2.0, 1.0)
    for score in scores.values():
        del score["method"]
    assert not retrain.model_issued(scores[START])
    assert retrain.paired_errors(scores[START]) == []
    assert retrain.compare(scores, START + timedelta(days=19)) is None


def test_a_comparison_names_its_day() -> None:
    last = START + timedelta(days=19)
    compared = retrain.compare(_run(20, 2.0, 1.0), last)
    assert compared == retrain.Comparison(last, 20, 20, 2.0, 1.0)

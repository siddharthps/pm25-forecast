"""The retrain rule: the promoted model against persistence on the same monitor-days (D-013, D-087).

A day is judged only if the promoted model issued it. Its comparison pools the absolute errors of
every monitor-day scored for both forecasts over the 30 days ending that day, counting only
days the model issued, as cross-validation pools them. With fewer than 20 such days, the day has
no comparison. The model is worse when its pooled MAE is strictly greater than persistence's.

The rule flags on the 14th compared day in a row that is worse, once per streak. A day without a
comparison neither adds to nor breaks the streak; a compared day that isn't worse ends it.

Retraining stays a manual, logged decision (D-013): the flag asks the owner to look.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

__all__ = [
    "MIN_DAYS",
    "STREAK_DAYS",
    "WINDOW_DAYS",
    "Comparison",
    "RetrainFlag",
    "compare",
    "flags",
    "model_issued",
    "paired_errors",
    "settled_through",
]

WINDOW_DAYS = 30
MIN_DAYS = 20
STREAK_DAYS = 14
PERSISTENCE = "persistence"


@dataclass(frozen=True)
class Comparison:
    day: date
    n_days: int
    n_monitor_days: int
    model_mae: float
    persistence_mae: float

    @property
    def worse(self) -> bool:
        return self.model_mae > self.persistence_mae


@dataclass(frozen=True)
class RetrainFlag:
    day: date
    streak_start: date


def model_issued(score: Mapping[str, Any]) -> bool:
    """True when the promoted model, not persistence, issued the scored day."""
    method: str = score.get("method", PERSISTENCE)
    return method != PERSISTENCE


def paired_errors(score: Mapping[str, Any]) -> list[tuple[float, float]]:
    """(model, persistence) absolute errors on each monitor scored for both, by site."""
    kept = score.get("persistence")
    if not model_issued(score) or kept is None:
        return []
    persisted = {m["site_id"]: float(m["abs_error_ug_m3"]) for m in kept["monitors"]}
    return [
        (float(m["abs_error_ug_m3"]), persisted[m["site_id"]])
        for m in score["monitors"]
        if m["site_id"] in persisted
    ]


def compare(scores: Mapping[date, Mapping[str, Any]], day: date) -> Comparison | None:
    """The day's comparison, or None if the model didn't issue it or too few days count."""
    own = scores.get(day)
    if own is None or not paired_errors(own):
        return None
    pairs: list[tuple[float, float]] = []
    n_days = 0
    for offset in range(WINDOW_DAYS):
        found = scores.get(day - timedelta(days=offset))
        day_pairs = paired_errors(found) if found is not None else []
        if day_pairs:
            n_days += 1
            pairs.extend(day_pairs)
    if n_days < MIN_DAYS:
        return None
    return Comparison(
        day=day,
        n_days=n_days,
        n_monitor_days=len(pairs),
        model_mae=sum(m for m, _ in pairs) / len(pairs),
        persistence_mae=sum(p for _, p in pairs) / len(pairs),
    )


def flags(scores: Mapping[date, Mapping[str, Any]], through: date) -> list[RetrainFlag]:
    """Every flag the rule raises on the scored days up to `through`, oldest first."""
    raised: list[RetrainFlag] = []
    streak = 0
    start: date | None = None
    for day in sorted(d for d in scores if d <= through):
        compared = compare(scores, day)
        if compared is None:
            continue
        if not compared.worse:
            streak, start = 0, None
            continue
        streak += 1
        start = start or day
        if streak == STREAK_DAYS:
            raised.append(RetrainFlag(day=day, streak_start=start))
    return raised


def settled_through(due: Sequence[date], failed: Iterable[date]) -> date:
    """The last day the rule may judge: the day before the oldest due day that failed to score.

    Without a failure, every due day is scored or has nothing to score, so the newest due day is
    settled. A failed day may still be scored by a later run, which could change the comparison
    of every day after it (owner's choice, 2026-12-08: judge a day only once all before it are
    settled). Days older than the due week are never scored again, so they are settled as they are.
    """
    pending = list(failed)
    if not pending:
        return max(due)
    return min(pending) - timedelta(days=1)

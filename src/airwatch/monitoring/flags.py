"""Flag files the watchdog relays as an email (and, for a retrain flag, a GitHub issue) (D-087).

The daily job only writes the files; the watchdog Lambda sends them (#235, owner's choice). Each
file is created once, so a retry or a rerun never writes it twice, and it holds dates, counts,
rule names and error types, never a measurement (#56).

- **Retrain** (`reports/flags/retrain/day=<D>/flag.json`): every day the retrain rule flags,
  judged from the stored scores only through the last settled day (`retrain.settled_through`).
- **Scoring failed** (`reports/flags/scoring/forecast_date=<run day>/note.json`): the days the
  run couldn't score and their error types, one note per run day (email only, no issue; owner's
  choice, 2026-12-08). It keeps D-042's promise of an email for a failed scoring.
"""

import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from airwatch.forecast.record import SCORE_PREFIX, Store
from airwatch.monitoring import retrain
from airwatch.monitoring.score import due_days
from airwatch.timeutil import ensure_utc

__all__ = [
    "PREFIX",
    "FlagsOutcome",
    "check",
    "note_key",
    "read_scores",
    "retrain_key",
]

PREFIX = "reports/flags/"
RULE = "D-087"


@dataclass(frozen=True)
class FlagsOutcome:
    settled_through: date
    retrain: tuple[retrain.RetrainFlag, ...]
    note: dict[str, Any] | None
    written: tuple[str, ...]


def retrain_key(day: date) -> str:
    return f"{PREFIX}retrain/day={day.isoformat()}/flag.json"


def note_key(target: date) -> str:
    return f"{PREFIX}scoring/forecast_date={target.isoformat()}/note.json"


def _encode(data: dict[str, Any]) -> bytes:
    return (json.dumps(data, indent=2, sort_keys=True) + "\n").encode("utf-8")


def read_scores(private: Store) -> dict[date, dict[str, Any]]:
    """Every stored score, by the day it scores."""
    scores: dict[date, dict[str, Any]] = {}
    for key in private.list_keys(SCORE_PREFIX):
        raw = private.get(key) if key.endswith("/score.json") else None
        if raw is not None:
            score = json.loads(raw)
            scores[date.fromisoformat(score["forecast_date"])] = score
    return scores


def _retrain_body(flag: retrain.RetrainFlag, written_at: datetime) -> dict[str, Any]:
    return {
        "kind": "retrain",
        "day": flag.day.isoformat(),
        "streak_start": flag.streak_start.isoformat(),
        "streak_days": retrain.STREAK_DAYS,
        "rule": RULE,
        "written_at_utc": ensure_utc(written_at).isoformat(),
    }


def _note_body(
    target: date, failures: Iterable[tuple[date, str]], written_at: datetime
) -> dict[str, Any]:
    return {
        "kind": "scoring_failed",
        "forecast_date": target.isoformat(),
        "failed": [{"day": day.isoformat(), "error": kind} for day, kind in failures],
        "written_at_utc": ensure_utc(written_at).isoformat(),
    }


def check(  # noqa: PLR0913  (each argument is one injected edge or the run's context)
    private: Store,
    *,
    target: date,
    now: datetime,
    failures: tuple[tuple[date, str], ...],
    written_at: datetime,
    write: bool,
) -> FlagsOutcome:
    """Judge the retrain rule and note a failed scoring; `write=False` writes nothing."""
    through = retrain.settled_through(due_days(now), [day for day, _ in failures])
    raised = tuple(retrain.flags(read_scores(private), through))
    note = _note_body(target, failures, written_at) if failures else None
    files = [(retrain_key(f.day), _retrain_body(f, written_at)) for f in raised]
    if note is not None:
        files.append((note_key(target), note))
    written = (
        tuple(key for key, body in files if private.create_if_absent(key, _encode(body)))
        if write
        else ()
    )
    return FlagsOutcome(settled_through=through, retrain=raised, note=note, written=written)

"""Flag files for the watchdog to relay (#233, D-087): written once, holding no data value.

- A retrain flag goes to `reports/flags/retrain/day=<D>/flag.json` for each day the rule flags,
  judged only through the last settled day; a rerun or a retry never writes it twice.
- A failed scoring writes one note per run day to `reports/flags/scoring/...`: the days and
  their error types, which the watchdog emails (no issue; owner's choice, 2026-12-08).
- A dry run computes and writes nothing.
"""

import json
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from airwatch.forecast.record import score_key
from airwatch.monitoring import flags, retrain
from airwatch.monitoring import score as sc
from tests.unit.forecast.fakes import MemoryStore

FIRST = date(2027, 1, 1)
FIRST_WORSE = FIRST + timedelta(days=19)
FLAG_DAY = FIRST_WORSE + timedelta(days=13)
WRITTEN = datetime(2027, 2, 6, 12, tzinfo=UTC)


def _score(day: date, model: float, persistence: float = 1.0) -> dict[str, Any]:
    return {
        "forecast_date": day.isoformat(),
        "method": "tcn",
        "monitors": [{"site_id": "040130019", "abs_error_ug_m3": model}],
        "persistence": {"monitors": [{"site_id": "040130019", "abs_error_ug_m3": persistence}]},
    }


def _store(last: date = FLAG_DAY) -> MemoryStore:
    """19 tied days, then the model worse every day up to `last`."""
    store = MemoryStore()
    day = FIRST
    while day <= last:
        model = 1.0 if day < FIRST_WORSE else 2.0
        store.put(score_key(day), json.dumps(_score(day, model)).encode())
        day += timedelta(days=1)
    store.put("reports/scores/notes.txt", b"not a score")
    return store


def _check(
    store: MemoryStore,
    *,
    newest: date = FLAG_DAY,
    failures: tuple[tuple[date, str], ...] = (),
    write: bool = True,
    target: date | None = None,
) -> flags.FlagsOutcome:
    return flags.check(
        store,
        target=target or newest + timedelta(days=3),
        now=sc.score_ready_at(newest),
        failures=failures,
        written_at=WRITTEN,
        write=write,
    )


def test_the_rules_flag_is_written_once() -> None:
    store = _store()
    outcome = _check(store)
    key = "reports/flags/retrain/day=2027-02-02/flag.json"
    assert outcome.retrain == (retrain.RetrainFlag(FLAG_DAY, FIRST_WORSE),)
    assert outcome.written == (key,)
    assert json.loads(store.objects[key]) == {
        "kind": "retrain",
        "day": "2027-02-02",
        "streak_start": "2027-01-20",
        "streak_days": 14,
        "rule": "D-087",
        "written_at_utc": "2027-02-06T12:00:00+00:00",
    }
    before = dict(store.objects)
    again = flags.check(
        store,
        target=FLAG_DAY + timedelta(days=4),
        now=sc.score_ready_at(FLAG_DAY + timedelta(days=1)),
        failures=(),
        written_at=WRITTEN + timedelta(days=1),
        write=True,
    )
    assert again.written == ()
    assert store.objects == before


def test_scores_read_back_are_the_stored_ones_by_their_day() -> None:
    store = _store()
    scores = flags.read_scores(store)
    assert sorted(scores) == [FIRST + timedelta(days=i) for i in range(33)]
    assert scores[FLAG_DAY]["monitors"][0]["abs_error_ug_m3"] == 2.0


def test_a_pending_failed_day_holds_the_judgment_back() -> None:
    store = _store()
    outcome = _check(store, failures=((FLAG_DAY, "ConnectionError"),))
    assert outcome.settled_through == FLAG_DAY - timedelta(days=1)
    assert outcome.retrain == ()
    assert not [k for k in store.objects if k.startswith("reports/flags/retrain/")]


def test_a_dry_run_reports_and_writes_nothing() -> None:
    store = _store()
    before = dict(store.objects)
    outcome = _check(store, failures=((FLAG_DAY, "KeyError"),), write=False)
    assert outcome.written == ()
    assert outcome.note is not None
    assert store.objects == before


def test_a_failed_scoring_writes_one_note_per_run_day() -> None:
    store = _store()
    target = FLAG_DAY + timedelta(days=3)
    failures = ((FLAG_DAY, "ConnectionError"), (FLAG_DAY - timedelta(days=2), "KeyError"))
    first = _check(store, failures=failures, target=target)
    key = "reports/flags/scoring/forecast_date=2027-02-05/note.json"
    assert first.written == (key,)
    assert json.loads(store.objects[key]) == {
        "kind": "scoring_failed",
        "forecast_date": "2027-02-05",
        "failed": [
            {"day": "2027-02-02", "error": "ConnectionError"},
            {"day": "2027-01-31", "error": "KeyError"},
        ],
        "written_at_utc": "2027-02-06T12:00:00+00:00",
    }
    retry = _check(store, failures=failures[:1], target=target)
    assert retry.written == ()
    assert json.loads(store.objects[key])["failed"][1]["error"] == "KeyError"


def test_no_failure_means_no_note() -> None:
    store = _store()
    outcome = _check(store)
    assert outcome.note is None
    assert not [k for k in store.objects if k.startswith("reports/flags/scoring/")]


def _values(data: Any) -> list[Any]:
    if isinstance(data, dict):
        return [v for x in data.values() for v in _values(x)]
    if isinstance(data, list):
        return [v for x in data for v in _values(x)]
    return [data]


def test_a_flag_file_holds_dates_counts_and_names_never_a_measurement() -> None:
    store = _store()
    _check(store, failures=((FLAG_DAY, "ConnectionError"),), target=FLAG_DAY + timedelta(days=9))
    _check(store, newest=FLAG_DAY + timedelta(days=5), target=FLAG_DAY + timedelta(days=8))
    written = [json.loads(v) for k, v in store.objects.items() if k.startswith(flags.PREFIX)]
    assert len(written) == 2
    for value in [v for body in written for v in _values(body)]:
        assert isinstance(value, str | int)
        assert not isinstance(value, float | bool)


def test_flags_live_under_reports_where_the_pipeline_may_write() -> None:
    assert flags.PREFIX == "reports/flags/"
    assert flags.retrain_key(FLAG_DAY).startswith(flags.PREFIX)
    assert flags.note_key(FLAG_DAY).startswith(flags.PREFIX)


def test_an_unreadable_score_is_refused_by_type() -> None:
    store = _store()
    store.put(score_key(FIRST), b"{not json")
    with pytest.raises(json.JSONDecodeError):
        flags.read_scores(store)


def test_a_flag_file_is_byte_stable() -> None:
    store = _store()
    _check(store, failures=((FLAG_DAY - timedelta(days=1), "KeyError"),), target=FLAG_DAY)
    _check(store, newest=FLAG_DAY + timedelta(days=1))
    for key in (flags.retrain_key(FLAG_DAY), flags.note_key(FLAG_DAY)):
        raw = store.objects[key]
        assert raw == (json.dumps(json.loads(raw), indent=2, sort_keys=True) + "\n").encode()

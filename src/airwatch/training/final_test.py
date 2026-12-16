"""T27: the 2025 test, read once (#33; D-008, D-014, D-045, D-106, D-112).

The only module that creates T27's key (`evaluation.guard.TestRead`, D-091). It hands one out
only through the gate:

- **The freeze flag:** the typed `--test-read-2025`, and the date in America/Chicago on or after
  the freeze day, `FREEZE_DAY` (D-014). Both are checked before anything is written.
- **The markers,** write-once in the private bucket under `reports/test-read/2025/`:
  `started.json` before any 2025 row is read, `finished.json` once every output is written.
  Each holds the time, the commit and the retry's D-entry, never a score.
- **Never twice:** with `finished.json` there, the gate stays shut. With `started.json` alone
  (a run that crashed), it opens once more only for `--retry-after-crash D-NNN`, naming a
  D-entry newer than D-112 that `notes/DECISIONS.md` holds, while no output file holds a test
  value; `retry.json` is write-once too, so there is one retry at most.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from airwatch.errors import ReportableError
from airwatch.evaluation.guard import TestRead, filled_test_keys
from airwatch.observations.metadata import TEST_YEAR
from airwatch.timeutil import ISSUE_TZ, ensure_utc, to_local

if TYPE_CHECKING:
    from airwatch.storage import S3Store

__all__ = [
    "FINISHED",
    "FREEZE_DAY",
    "RETRY",
    "STARTED",
    "Ask",
    "GateError",
    "close_gate",
    "freeze_open",
    "open_gate",
    "outputs_hold_test_values",
]

FREEZE_DAY = date(2026, 12, 23)
FREEZE_TZ = ISSUE_TZ
THIS_DECISION = 112
MARKERS = f"reports/test-read/{TEST_YEAR}/"
STARTED = f"{MARKERS}started.json"
FINISHED = f"{MARKERS}finished.json"
RETRY = f"{MARKERS}retry.json"
D_ID = re.compile(r"D-(\d{3})")


class GateError(ReportableError):
    """The test read's gate stays shut (D-008, D-112)."""


@dataclass(frozen=True)
class Ask:
    """What the command asked for: the flag, a retry's D-entry, the clock and the commit."""

    flag: bool
    retry: str | None
    now: datetime
    commit: str


def freeze_open(now: datetime) -> bool:
    """Whether the date in America/Chicago at `now` is on or after the freeze day."""
    return to_local(now, FREEZE_TZ).date() >= FREEZE_DAY


def _marker(now: datetime, commit: str, retry: str | None) -> bytes:
    body = {
        "year": TEST_YEAR,
        "at_utc": ensure_utc(now).isoformat(),
        "commit": commit,
        "retry": retry,
    }
    return (json.dumps(body, indent=1) + "\n").encode("utf-8")


def _require_new_decision(retry: str, decisions: str) -> None:
    match = D_ID.fullmatch(retry)
    why = None
    if match is None:
        why = f"{retry} is not a D-entry's id"
    elif int(match.group(1)) <= THIS_DECISION:
        why = f"{retry} is not newer than D-{THIS_DECISION}"
    elif not re.search(rf"^## {retry} ·", decisions, flags=re.MULTILINE):
        why = f"{retry} is not in notes/DECISIONS.md"
    if why is not None:
        raise GateError(f"the retry needs a new D-entry: {why} (D-112)")


def open_gate(
    store: S3Store, ask: Ask, *, decisions: str, outputs_hold_test_values: bool
) -> TestRead:
    """T27's key, once the flag, the clock and the markers allow it; a GateError otherwise."""
    if not ask.flag:
        raise GateError("the test read needs --test-read-2025 (D-112)")
    if not freeze_open(ask.now):
        there = to_local(ask.now, FREEZE_TZ).date()
        raise GateError(
            f"the freeze opens on {FREEZE_DAY} in {FREEZE_TZ.key} (D-014); it is {there} there"
        )
    if store.get(FINISHED) is not None:
        raise GateError(f"the {TEST_YEAR} test was read already: never twice (D-008)")
    started = store.get(STARTED) is not None
    if ask.retry is None:
        if started:
            raise GateError(
                "a test read started and never finished: "
                "a retry needs a new D-entry and --retry-after-crash (D-112)"
            )
        if not store.create_if_absent(STARTED, _marker(ask.now, ask.commit, None)):
            raise GateError("another test read started first (D-112)")
        return TestRead()
    if not started:
        raise GateError("nothing to retry: no test read has started (D-112)")
    _require_new_decision(ask.retry, decisions)
    if outputs_hold_test_values:
        raise GateError(
            "an output file holds a test value: a retry would be a second read (D-008, D-112)"
        )
    if not store.create_if_absent(RETRY, _marker(ask.now, ask.commit, ask.retry)):
        raise GateError("the one retry is used already (D-112)")
    return TestRead()


def close_gate(store: S3Store, now: datetime, commit: str) -> None:
    """Write `finished.json` once every output is written; refuse a second one."""
    if store.get(STARTED) is None:
        raise GateError("no test read has started (D-112)")
    if not store.create_if_absent(FINISHED, _marker(now, commit, None)):
        raise GateError("the finished marker is there already (D-112)")


def _read(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _any_value(node: object) -> bool:
    if isinstance(node, dict):
        return any(_any_value(v) for v in node.values())
    if isinstance(node, list):
        return any(_any_value(v) for v in node)
    return node is not None


def outputs_hold_test_values(results_dir: Path) -> bool:
    """Whether any output file in `results_dir` holds a test value, or can't be read to tell."""
    results = _read(results_dir / "results.json")
    months = _read(results_dir / "chart_months.json")
    bad_air = _read(results_dir / "chart_bad_air.json")
    models = _read(results_dir / "chart_models.json")
    if not all(isinstance(x, dict) for x in (results, months, bad_air, models)):
        return True
    month_rows = months.get("months", [])
    bars = bad_air.get("bars", [])
    return bool(
        filled_test_keys(results)
        or _any_value([[m.get("rows"), m.get("mae")] for m in month_rows])
        or bad_air.get("bad_air_days") is not None
        or _any_value([[b.get("called"), b.get("recall")] for b in bars])
        or any(_any_value(p.get("test")) for p in models.get("panels", []))
    )

"""#212's dry-run check (`scripts/model_dry_run.py`): it reads, and can never write.

The view of a bucket serves the in-memory pointer and model, hides the day's record, passes
every other read through, and refuses every write. A real dry run through it writes nothing,
and `problems` fails a fallback, another method, a missed monitor or an insane forecast.
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
from datetime import timedelta
from types import ModuleType
from typing import Any

import pytest

from airwatch.features.daily import encode_rows, rows_key
from airwatch.forecast.pointer import POINTER_KEY
from airwatch.forecast.record import record_key
from airwatch.forecast.run import RunOutcome, run_daily
from airwatch.training.registry import build_pointer, encode_pointer
from tests.repo_config import ROOT
from tests.unit.forecast.fakes import (
    ISSUE_AT,
    PHOENIX,
    SITES,
    TARGET,
    FakeServed,
    MemoryStore,
    feature_rows,
    fetcher,
    observed_day,
)


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "model_dry_run", ROOT / "scripts/model_dry_run.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


dry = _script()

WRITTEN_WITH = {"f2d6c1f09e2d": "1.9.1"}


def test_the_lock_keeps_the_scikit_learn_that_wrote_the_model_file() -> None:
    """D-121: the file's preparation is a scikit-learn pickle, unsupported in any other version.
    A new final file has a new prefix, so it fails here until its own version is written down."""
    assert importlib.metadata.version("scikit-learn") == WRITTEN_WITH[dry.FINAL_SHA_PREFIX]


def view(base: MemoryStore, extra: dict[str, bytes] | None = None) -> Any:
    return dry.ReadOnlyStore(base, extra or {}, frozenset({record_key(TARGET)}))


def test_the_view_serves_extras_hides_the_record_and_passes_other_reads() -> None:
    base = MemoryStore()
    base.put(record_key(TARGET), b"recorded")
    base.put("records/other.json", b"other")
    seen = view(base, {POINTER_KEY: b"pointer"})
    assert seen.get(POINTER_KEY) == b"pointer"
    assert seen.get(record_key(TARGET)) is None
    assert seen.get("records/other.json") == b"other"
    assert seen.list_keys("records/") == ["records/other.json"]
    assert seen.list_keys("models/") == [POINTER_KEY]


@pytest.mark.parametrize("write", ["put", "create_if_absent"])
def test_the_view_refuses_every_write(write: str) -> None:
    base = MemoryStore()
    with pytest.raises(dry.WriteRefusedError, match=r"^dry run: refused a write of 1 bytes to k$"):
        getattr(view(base), write)("k", b"x")
    assert base.objects == {}


def test_a_real_dry_run_through_the_view_forecasts_and_writes_nothing() -> None:
    base = MemoryStore()
    base.put(record_key(TARGET), b"the 06:00 run's record")
    for back in (0, 1, 2):
        day = TARGET - timedelta(days=back)
        base.put(rows_key(day), encode_rows(feature_rows([day])))
    before = dict(base.objects)
    model = b"model file"
    pointer = build_pointer(model, method="tcn", mlflow_run_id=dry.FINAL_RUN, promoted_at=ISSUE_AT)
    outcome = run_daily(
        TARGET,
        fetch_day=fetcher(observed_day()),
        private=view(base, {POINTER_KEY: encode_pointer(pointer), pointer["model_key"]: model}),
        public=view(MemoryStore()),
        now=lambda: ISSUE_AT + timedelta(hours=1),
        tz=PHOENIX,
        sites=SITES,
        publish=False,
        serve=lambda _: FakeServed(),
    )
    assert dry.problems(outcome, SITES) == []
    assert outcome.record["model"]["sha256"] == pointer["sha256"]
    assert base.objects == before


def _outcome(**changes: Any) -> RunOutcome:
    record = {
        "method": "tcn",
        "forecasts": [{"site_id": s, "forecast_ug_m3": 9.5, "padded_days": 0} for s in SITES],
    }
    record |= changes.pop("record", {})
    return RunOutcome(
        changes.get("status", "dry_run"),
        record,
        published=False,
        fallback=changes.get("fallback"),
    )


@pytest.mark.parametrize(
    ("outcome", "problem"),
    [
        (_outcome(status="already_recorded"), "status already_recorded, not dry_run"),
        (_outcome(fallback="no_feature_rows"), "fell back to persistence (no_feature_rows)"),
        (_outcome(record={"method": "persistence"}), "method persistence, not tcn"),
        (
            _outcome(record={"forecasts": [{"site_id": SITES[0], "forecast_ug_m3": 9.5}]}),
            f"1 monitor(s) without a forecast: {SITES[1]}",
        ),
        (
            _outcome(
                record={
                    "forecasts": [
                        {"site_id": SITES[0], "forecast_ug_m3": float("nan")},
                        {"site_id": SITES[1], "forecast_ug_m3": -0.1},
                    ]
                }
            ),
            f"forecast outside 0 to 1000: {SITES[0]}, {SITES[1]}",
        ),
    ],
    ids=["reused", "fallback", "method", "missed", "insane"],
)
def test_each_problem_fails_the_check_by_name(outcome: RunOutcome, problem: str) -> None:
    assert dry.problems(outcome, SITES) == [problem]


def test_a_sane_outcome_has_no_problem_and_the_band_includes_its_ends() -> None:
    record = {
        "method": "tcn",
        "forecasts": [
            {"site_id": SITES[0], "forecast_ug_m3": 0.0},
            {"site_id": SITES[1], "forecast_ug_m3": 1000.0},
        ],
    }
    assert dry.problems(_outcome(record=record), SITES) == []

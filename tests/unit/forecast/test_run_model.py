"""The daily run with a promoted model (#212, D-084, D-066).

- The record (version 2) issues the model's forecast under `forecasts`, names the model file,
  its sha256 and setting, and keeps persistence's own forecast, as issued, beside it.
- No pointer: persistence is issued, the `model` block is null, persistence sits beside it too.
- A morning the model can't forecast at all (no target-day rows, or its forecast fails):
  persistence is issued and recorded, the `model` block names the reason, and the outcome
  carries it so the job can fail the run after scoring and CAMS.
- A model file that won't load, or a method mismatch, refuses the run before any fetch.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import timedelta
from typing import Any

import pytest

from airwatch.features.build import FEATURES_VERSION
from airwatch.features.daily import encode_rows, rows_key
from airwatch.forecast.pointer import POINTER_KEY, PointerError
from airwatch.forecast.record import RECORD_VERSION, record_key
from airwatch.forecast.run import NoForecastError, run_daily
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

A, B = SITES
FILE = b"a promoted model file"
SHA = hashlib.sha256(FILE).hexdigest()
KEY = f"models/promoted/{SHA}.bin"
RUN_ID = "0123456789abcdef0123456789abcdef"


def promoted(method: str = "tcn") -> MemoryStore:
    store = MemoryStore()
    store.put(KEY, FILE)
    body = {
        "version": 1,
        "model_key": KEY,
        "sha256": SHA,
        "features_version": FEATURES_VERSION,
        "method": method,
        "mlflow_run_id": RUN_ID,
        "promoted_at_utc": "2026-12-08T18:00:00Z",
    }
    store.put(POINTER_KEY, json.dumps(body).encode())
    for back in (1, 2):
        day = TARGET - timedelta(days=back)
        store.put(rows_key(day), encode_rows(feature_rows([day])))
    return store


def run(
    private: MemoryStore,
    *,
    served: Any = None,
    today: Any = "default",
    hours: dict[str, int] | None = None,
    publish: bool = True,
) -> Any:
    rows = feature_rows([TARGET], pm=12.0) if isinstance(today, str) else today
    return run_daily(
        TARGET,
        fetch_day=fetcher(observed_day(hours)),
        private=private,
        public=MemoryStore(),
        now=lambda: ISSUE_AT + timedelta(hours=1),
        tz=PHOENIX,
        sites=SITES,
        publish=publish,
        feature_rows=rows,
        serve=lambda _: served if served is not None else FakeServed(),
    )


def test_the_record_issues_the_models_forecast_and_names_its_file() -> None:
    outcome = run(promoted())
    record = outcome.record
    assert outcome.status == "recorded"
    assert outcome.fallback is None
    assert RECORD_VERSION == 2
    assert record["version"] == 2
    assert record["method"] == "tcn"
    assert record["forecasts"] == [
        {"site_id": s, "forecast_ug_m3": pytest.approx(32 / 3), "padded_days": 0} for s in SITES
    ]
    assert record["no_forecast"] == []
    assert record["model"] == {
        "model_key": KEY,
        "sha256": SHA,
        "method": "tcn",
        "features_version": FEATURES_VERSION,
        "mlflow_run_id": RUN_ID,
        "setting": {"window": 3, "channels": 4},
        "fallback": None,
    }


def test_persistence_is_kept_as_issued_beside_the_models_forecast() -> None:
    record = run(promoted(), hours={B: 10}).record
    alone = run(MemoryStore(), hours={B: 10}).record
    assert [f["site_id"] for f in record["forecasts"]] == [A, B]
    assert record["persistence"] == {
        "forecasts": alone["forecasts"],
        "no_forecast": alone["no_forecast"],
    }
    assert [f["site_id"] for f in alone["forecasts"]] == [A]
    assert alone["no_forecast"] == [{"site_id": B, "n_hours": 10}]


def test_the_recorded_record_is_the_one_stored() -> None:
    private = promoted()
    outcome = run(private)
    assert json.loads(private.objects[record_key(TARGET)]) == json.loads(json.dumps(outcome.record))


def test_without_a_pointer_persistence_is_issued_and_kept_beside_itself() -> None:
    record = run(MemoryStore()).record
    assert record["version"] == 2
    assert record["method"] == "persistence"
    assert record["model"] is None
    assert record["persistence"] == {
        "forecasts": record["forecasts"],
        "no_forecast": record["no_forecast"],
    }


def test_no_target_day_rows_issue_persistence_and_name_the_fallback() -> None:
    private = promoted()
    outcome = run(private, today=None)
    record = outcome.record
    assert outcome.status == "recorded"
    assert outcome.fallback == "no_feature_rows"
    assert record["method"] == "persistence"
    assert record["forecasts"] == record["persistence"]["forecasts"]
    assert record["no_forecast"] == record["persistence"]["no_forecast"]
    assert record["model"]["fallback"] == "no_feature_rows"
    assert record_key(TARGET) in private.objects


def test_a_failing_model_forecast_issues_persistence_naming_the_error_type() -> None:
    outcome = run(promoted(), served=FakeServed(bad=True))
    assert outcome.fallback == "model_failed: ModelForecastError"
    assert outcome.record["method"] == "persistence"
    assert outcome.record["model"]["fallback"] == "model_failed: ModelForecastError"


def test_the_model_issues_even_when_persistence_has_no_valid_day() -> None:
    record = run(promoted(), hours={A: 3, B: 4}).record
    assert record["method"] == "tcn"
    assert len(record["forecasts"]) == 2
    assert record["persistence"]["forecasts"] == []


def test_a_fallback_without_any_valid_day_records_nothing() -> None:
    private = promoted()
    with pytest.raises(NoForecastError):
        run(private, today=None, hours={A: 3, B: 4})
    assert record_key(TARGET) not in private.objects


def test_a_dry_run_forecasts_from_this_mornings_rows_and_writes_nothing() -> None:
    private = promoted()
    before = dict(private.objects)
    outcome = run(private, publish=False)
    assert outcome.status == "dry_run"
    assert outcome.record["method"] == "tcn"
    assert private.objects == before


@pytest.mark.parametrize(
    ("method", "served", "why"),
    [
        pytest.param("lstm", FakeServed(model="TCN"), "pointer_method_mismatch", id="mismatch"),
        pytest.param("tcn", "unreadable", "model_file_unreadable", id="unreadable"),
    ],
)
def test_an_untrusted_model_refuses_the_run_before_any_fetch(
    method: str, served: Any, why: str
) -> None:
    private = promoted(method)
    before = dict(private.objects)
    fetch = fetcher(observed_day())

    def serve(_: bytes) -> Any:
        if served == "unreadable":
            raise ValueError("bad zip")
        return served

    with pytest.raises(PointerError, match=f"^{why}:"):
        run_daily(
            TARGET,
            fetch_day=fetch,
            private=private,
            public=MemoryStore(),
            now=lambda: ISSUE_AT + timedelta(hours=1),
            tz=PHOENIX,
            sites=SITES,
            publish=True,
            feature_rows=feature_rows([TARGET]),
            serve=serve,
        )
    assert fetch.calls == 0  # type: ignore[attr-defined]
    assert private.objects == before


def test_a_day_already_recorded_is_reused_without_a_fallback_signal() -> None:
    private = promoted()
    run(private, today=None)
    again = run(private)
    assert again.status == "already_recorded"
    assert again.record["method"] == "persistence"
    assert again.fallback is None


def test_a_dry_run_reports_its_fallback_so_the_job_still_fails() -> None:
    outcome = run(promoted(), today=None, publish=False)
    assert (outcome.status, outcome.fallback) == ("dry_run", "no_feature_rows")


class LosesTheRace(MemoryStore):
    """Another run writes the day's record between this run's check and its write."""

    def __init__(self, other: dict[str, Any]) -> None:
        super().__init__()
        self.other = other

    def create_if_absent(self, key: str, data: bytes) -> bool:
        if key == record_key(TARGET):
            self.objects[key] = json.dumps(self.other).encode()
            return False
        return super().create_if_absent(key, data)


def test_a_run_that_loses_the_race_reports_no_fallback_of_its_own() -> None:
    other = run(promoted(), publish=False).record
    private = LosesTheRace(other)
    private.objects.update(promoted().objects)
    outcome = run(private, today=None)
    assert (outcome.status, outcome.fallback) == ("already_recorded", None)
    assert outcome.record == json.loads(json.dumps(other))


def _lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == "airwatch.forecast.run"]


def test_each_ending_logs_its_day_method_and_counts(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="airwatch"):
        run(promoted(), publish=False)
        run(promoted())
        run(promoted(), today=None)
        other = run(promoted(), publish=False).record
        private = LosesTheRace(other)
        private.objects.update(promoted().objects)
        run(private, hours={B: 10})
    assert _lines(caplog) == [
        f"{TARGET}: dry run, tcn, 2 monitor(s) forecast; nothing written",
        f"{TARGET}: recorded, tcn, 2 monitor(s), 0 without a forecast (published: True)",
        f"{TARGET}: no feature rows for the model",
        f"{TARGET}: recorded, persistence, 2 monitor(s), 0 without a forecast (published: True)",
        f"{TARGET}: dry run, tcn, 2 monitor(s) forecast; nothing written",
        f"{TARGET}: another run's record reused, tcn, 2 monitor(s), 0 without a forecast "
        "(published: True)",
    ]


def test_the_record_says_when_it_was_generated_in_utc() -> None:
    record = run(promoted()).record
    assert record["generated_at_utc"] == (ISSUE_AT + timedelta(hours=1)).isoformat()
    assert record["generated_at_utc"].endswith("+00:00")

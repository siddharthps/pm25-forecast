"""The model pointer, read by the daily run (#23, T17; D-066).

`models/production.json` names the promoted model file, its SHA-256 and the feature version it
was trained on. No pointer: the run keeps persistence, unless a model is required (from T23).
A pointer with a bad format, another feature version, a missing model file or a file whose
SHA-256 differs refuses the run, and so does a valid one until T23 wires model forecasts in.
"""

import hashlib
import json
from datetime import timedelta
from typing import Any

import pytest

from airwatch.errors import ReportableError
from airwatch.features.build import FEATURES_VERSION
from airwatch.forecast.pointer import POINTER_KEY, PointerError, load_model, parse_pointer
from airwatch.forecast.run import run_daily
from tests.unit.forecast.fakes import (
    ISSUE_AT,
    PHOENIX,
    SITES,
    TARGET,
    MemoryStore,
    fetcher,
    observed_day,
)

MODEL = b"a trained model, as bytes"
SHA = hashlib.sha256(MODEL).hexdigest()
KEY = f"models/promoted/{SHA}.bin"


def pointer(**changes: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "version": 1,
        "model_key": KEY,
        "sha256": SHA,
        "features_version": FEATURES_VERSION,
        "method": "ridge",
        "mlflow_run_id": "0123456789abcdef0123456789abcdef",
        "promoted_at_utc": "2026-12-15T18:00:00Z",
    }
    body.update(changes)
    return body


def store_with(body: dict[str, Any] | None, model: bytes | None = MODEL) -> MemoryStore:
    store = MemoryStore()
    if body is not None:
        store.put(POINTER_KEY, json.dumps(body).encode())
    if model is not None:
        store.put(KEY, model)
    return store


def test_the_pointer_lives_in_the_private_models_prefix() -> None:
    assert POINTER_KEY == "models/production.json"


def test_no_pointer_means_no_model() -> None:
    assert load_model(store_with(None), required=False) is None


def test_no_pointer_is_refused_once_a_model_is_required() -> None:
    with pytest.raises(PointerError, match=r"^pointer_missing: models/production.json"):
        load_model(store_with(None), required=True)


def test_a_valid_pointer_loads_its_model() -> None:
    loaded = load_model(store_with(pointer()), required=False)
    assert loaded is not None
    found, data = loaded
    assert data == MODEL
    assert (found.model_key, found.sha256, found.method) == (KEY, SHA, "ridge")
    assert found.features_version == FEATURES_VERSION
    assert (found.mlflow_run_id, found.promoted_at_utc) == (
        "0123456789abcdef0123456789abcdef",
        "2026-12-15T18:00:00Z",
    )


def test_a_hash_mismatch_is_refused() -> None:
    with pytest.raises(PointerError, match=r"^pointer_hash_mismatch: models/promoted/"):
        load_model(store_with(pointer(), model=MODEL + b"!"), required=False)


def test_a_missing_model_file_is_refused() -> None:
    with pytest.raises(PointerError, match=r"^pointer_model_missing: models/promoted/"):
        load_model(store_with(pointer(), model=None), required=False)


def test_another_feature_version_is_refused() -> None:
    with pytest.raises(PointerError, match=r"^pointer_features_mismatch: "):
        load_model(store_with(pointer(features_version="D-999")), required=False)


@pytest.mark.parametrize(
    ("raw", "why"),
    [
        (b"not json", "not JSON"),
        (b"[1, 2]", "not an object"),
        (json.dumps(pointer(version=2)).encode(), "version"),
        (json.dumps({k: v for k, v in pointer().items() if k != "sha256"}).encode(), "fields"),
        (json.dumps(pointer(extra=1)).encode(), "fields"),
        (json.dumps(pointer(sha256="ABC")).encode(), "sha256"),
        (json.dumps(pointer(sha256=SHA.upper())).encode(), "sha256"),
        (json.dumps(pointer(model_key="records/x.bin")).encode(), "model_key"),
        (json.dumps(pointer(model_key="models/production.json")).encode(), "model_key"),
        (json.dumps(pointer(method="")).encode(), "method"),
        (json.dumps(pointer(method=3)).encode(), "method"),
        (json.dumps(pointer(mlflow_run_id=None)).encode(), "mlflow_run_id"),
        (
            json.dumps(pointer(promoted_at_utc="2026-12-15T18:00:00")).encode(),
            "promoted_at_utc must be UTC with a Z$",
        ),
        (
            json.dumps(pointer(promoted_at_utc="yesterdayZ")).encode(),
            "promoted_at_utc is not a timestamp$",
        ),
    ],
)
def test_a_malformed_pointer_is_refused_with_its_reason(raw: bytes, why: str) -> None:
    with pytest.raises(PointerError, match=rf"^pointer_invalid: {why}"):
        parse_pointer(raw)


def test_refusals_are_reportable_and_never_quote_the_files_own_hash() -> None:
    assert issubclass(PointerError, ReportableError)
    with pytest.raises(PointerError) as caught:
        load_model(store_with(pointer(), model=b"other"), required=False)
    assert hashlib.sha256(b"other").hexdigest() not in str(caught.value)


def run(private: MemoryStore, **kwargs: Any) -> Any:
    return run_daily(
        TARGET,
        fetch_day=fetcher(observed_day()),
        private=private,
        public=MemoryStore(),
        now=lambda: ISSUE_AT + timedelta(hours=1),
        tz=PHOENIX,
        sites=SITES,
        publish=True,
        **kwargs,
    )


def test_without_a_pointer_the_daily_run_keeps_persistence() -> None:
    outcome = run(store_with(None, model=None))
    assert outcome.status == "recorded"
    assert outcome.record["method"] == "persistence"


def test_a_hash_mismatch_stops_the_daily_run_before_anything_is_written() -> None:
    private = store_with(pointer(), model=b"swapped")
    public = MemoryStore()
    fetch = fetcher(observed_day())
    with pytest.raises(PointerError, match=r"^pointer_hash_mismatch:"):
        run_daily(
            TARGET,
            fetch_day=fetch,
            private=private,
            public=public,
            now=lambda: ISSUE_AT + timedelta(hours=1),
            tz=PHOENIX,
            sites=SITES,
            publish=True,
        )
    assert fetch.calls == 0  # type: ignore[attr-defined]
    assert sorted(private.objects) == sorted([KEY, POINTER_KEY])
    assert public.objects == {}


def test_a_valid_pointer_is_refused_until_model_forecasts_are_wired_in() -> None:
    private = store_with(pointer())
    with pytest.raises(
        PointerError,
        match=r"^model_forecast_not_wired: ridge is promoted; model forecasts start in T23$",
    ):
        run(private)
    assert sorted(private.objects) == sorted([KEY, POINTER_KEY])


def test_a_required_model_without_a_pointer_stops_the_daily_run() -> None:
    private = store_with(None, model=None)
    with pytest.raises(PointerError, match=r"^pointer_missing:"):
        run(private, model_required=True)
    assert private.objects == {}


def test_a_day_already_recorded_is_reused_whatever_the_pointer_says() -> None:
    private = store_with(None, model=None)
    first = run(private)
    private.put(POINTER_KEY, b"broken")
    again = run(private)
    assert again.status == "already_recorded"
    assert again.record == first.record

"""Promotion and the tracking backup, run from the owner's PC (#23, T17; D-066).

Promotion stores the model under its own SHA-256, checks it back, then writes the pointer, so
the pointer never names a file that isn't there. The pointer it writes is one the daily run
accepts. Both commands are dry runs unless applied.
"""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from airwatch.errors import ReportableError
from airwatch.features.build import FEATURES_VERSION
from airwatch.forecast.pointer import POINTER_KEY, load_model
from airwatch.training.registry import (
    BACKUP_KEY,
    RegistryError,
    backup_tracking,
    build_pointer,
    encode_pointer,
    model_key,
    promote,
)
from tests.unit.forecast.fakes import MemoryStore

MODEL = b"model bytes"
SHA = hashlib.sha256(MODEL).hexdigest()
NOW = datetime(2026, 12, 15, 18, 0, 5, 123456, tzinfo=UTC)


def test_a_model_is_stored_under_its_own_hash() -> None:
    assert model_key(SHA) == f"models/promoted/{SHA}.bin"


def test_the_pointer_names_the_model_its_hash_and_the_feature_version() -> None:
    assert build_pointer(MODEL, method="ridge", mlflow_run_id="abc", promoted_at=NOW) == {
        "version": 1,
        "model_key": f"models/promoted/{SHA}.bin",
        "sha256": SHA,
        "features_version": FEATURES_VERSION,
        "method": "ridge",
        "mlflow_run_id": "abc",
        "promoted_at_utc": "2026-12-15T18:00:05Z",
    }


def test_the_pointer_file_is_byte_stable() -> None:
    body = build_pointer(MODEL, method="ridge", mlflow_run_id="abc", promoted_at=NOW)
    raw = encode_pointer(body)
    assert raw.startswith(b'{\n "features_version": ')
    assert raw.endswith(b',\n "version": 1\n}\n')
    assert json.loads(raw) == body
    assert raw == encode_pointer(dict(reversed(list(body.items()))))


def test_a_dry_run_writes_nothing() -> None:
    store = MemoryStore()
    out = promote(store, MODEL, method="ridge", mlflow_run_id="abc", now=lambda: NOW, apply=False)
    assert out.applied is False
    assert out.pointer["sha256"] == SHA
    assert store.objects == {}


def test_an_applied_promotion_writes_the_model_then_a_pointer_the_daily_run_accepts() -> None:
    store = MemoryStore()
    out = promote(store, MODEL, method="ridge", mlflow_run_id="abc", now=lambda: NOW, apply=True)
    assert out.applied is True
    assert out.pointer == build_pointer(MODEL, method="ridge", mlflow_run_id="abc", promoted_at=NOW)
    assert list(store.objects) == [model_key(SHA), POINTER_KEY]
    loaded = load_model(store, required=True)
    assert loaded is not None
    assert loaded[1] == MODEL
    assert loaded[0].method == "ridge"


def test_promoting_the_same_model_again_keeps_its_file() -> None:
    store = MemoryStore()
    promote(store, MODEL, method="ridge", mlflow_run_id="abc", now=lambda: NOW, apply=True)
    promote(store, MODEL, method="ridge", mlflow_run_id="def", now=lambda: NOW, apply=True)
    assert store.objects[model_key(SHA)] == MODEL
    assert json.loads(store.objects[POINTER_KEY])["mlflow_run_id"] == "def"


def test_a_stored_file_that_differs_is_refused_and_the_pointer_left_alone() -> None:
    store = MemoryStore()
    store.put(model_key(SHA), b"corrupt")
    store.put(POINTER_KEY, b"the old pointer")
    with pytest.raises(RegistryError, match=r"^stored_model_differs: models/promoted/"):
        promote(store, MODEL, method="ridge", mlflow_run_id="abc", now=lambda: NOW, apply=True)
    assert store.objects[POINTER_KEY] == b"the old pointer"


@pytest.mark.parametrize(("method", "run_id"), [("", "abc"), ("ridge", "")])
def test_a_pointer_the_daily_run_would_refuse_is_never_written(method: str, run_id: str) -> None:
    store = MemoryStore()
    with pytest.raises(ReportableError, match=r"^pointer_invalid:"):
        promote(store, MODEL, method=method, mlflow_run_id=run_id, now=lambda: NOW, apply=True)
    assert store.objects == {}


def test_an_empty_model_is_refused() -> None:
    with pytest.raises(RegistryError, match=r"^empty_model:"):
        promote(
            MemoryStore(), b"", method="ridge", mlflow_run_id="abc", now=lambda: NOW, apply=True
        )


def test_registry_errors_are_reportable() -> None:
    assert issubclass(RegistryError, ReportableError)


def test_the_backup_copies_the_tracking_store(tmp_path: Path) -> None:
    db = tmp_path / "mlflow.db"
    db.write_bytes(b"sqlite bytes")
    store = MemoryStore()
    assert backup_tracking(store, db, apply=False) == BACKUP_KEY
    assert store.objects == {}
    assert backup_tracking(store, db, apply=True) == BACKUP_KEY
    assert store.objects == {"models/mlflow/backup/mlflow.db": b"sqlite bytes"}


def test_a_missing_tracking_store_is_refused(tmp_path: Path) -> None:
    with pytest.raises(RegistryError, match=r"^tracking_store_missing: "):
        backup_tracking(MemoryStore(), tmp_path / "absent.db", apply=True)

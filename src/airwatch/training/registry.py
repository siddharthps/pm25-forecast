"""Promotion and the logbook's backup, run from the owner's PC (#23, T17; D-066).

Promotion stores the model under its own SHA-256 (`models/promoted/<sha256>.bin`), reads it
back and checks it, then writes `models/production.json`. The pointer is checked with the daily
run's own rules before anything is written, so it is never one the run would refuse, and it
never names a file that isn't there. Both commands are dry runs unless given `--apply`.

    AWS_PROFILE=pm25 uv run python -m airwatch.training.registry promote --model-file F \
        --method M --run-id R
    AWS_PROFILE=pm25 uv run python -m airwatch.training.registry backup
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from airwatch.errors import ReportableError
from airwatch.features.build import FEATURES_VERSION
from airwatch.forecast.pointer import (
    MODEL_PREFIX,
    POINTER_KEY,
    POINTER_VERSION,
    load_model,
    parse_pointer,
)
from airwatch.timeutil import ensure_utc

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from airwatch.forecast.record import Store

__all__ = [
    "BACKUP_KEY",
    "PromoteOutcome",
    "RegistryError",
    "backup_tracking",
    "build_pointer",
    "encode_pointer",
    "model_key",
    "promote",
]

log = logging.getLogger(__name__)

BACKUP_KEY = "models/mlflow/backup/mlflow.db"


class RegistryError(ReportableError):
    """A promotion or backup that can't be done safely."""


@dataclass(frozen=True)
class PromoteOutcome:
    pointer: dict[str, Any]
    applied: bool


def model_key(sha256: str) -> str:
    return f"{MODEL_PREFIX}{sha256}.bin"


def build_pointer(
    model: bytes, *, method: str, mlflow_run_id: str, promoted_at: datetime
) -> dict[str, Any]:
    sha = hashlib.sha256(model).hexdigest()
    stamp = ensure_utc(promoted_at).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "version": POINTER_VERSION,
        "model_key": model_key(sha),
        "sha256": sha,
        "features_version": FEATURES_VERSION,
        "method": method,
        "mlflow_run_id": mlflow_run_id,
        "promoted_at_utc": stamp,
    }


def encode_pointer(body: dict[str, Any]) -> bytes:
    return (json.dumps(body, indent=1, sort_keys=True) + "\n").encode("utf-8")


def promote(  # noqa: PLR0913  (the store, the model, what it is, the clock and the dry-run switch)
    store: Store,
    model: bytes,
    *,
    method: str,
    mlflow_run_id: str,
    now: Callable[[], datetime],
    apply: bool,
) -> PromoteOutcome:
    """Store the model, check it back, then point production at it. A dry run writes nothing."""
    if not model:
        raise RegistryError("empty_model: a model file has no bytes")
    body = build_pointer(model, method=method, mlflow_run_id=mlflow_run_id, promoted_at=now())
    raw = encode_pointer(body)
    parse_pointer(raw)
    if not apply:
        return PromoteOutcome(body, applied=False)
    key = body["model_key"]
    if store.get(key) is None:
        store.put(key, model)
    stored = store.get(key)
    if stored is None or hashlib.sha256(stored).hexdigest() != body["sha256"]:
        raise RegistryError(f"stored_model_differs: {key}")
    store.put(POINTER_KEY, raw)
    load_model(store, required=True)
    return PromoteOutcome(body, applied=True)


def backup_tracking(store: Store, db_path: Path, *, apply: bool) -> str:
    """Copy the local MLflow store to the private bucket (versioned, so every copy is kept)."""
    if not db_path.is_file():
        raise RegistryError(f"tracking_store_missing: {db_path.as_posix()}")
    if apply:
        store.put(BACKUP_KEY, db_path.read_bytes())
    return BACKUP_KEY


def main(argv: Sequence[str] | None = None) -> int:  # pragma: no cover  (real edges only)
    import boto3  # noqa: PLC0415

    from airwatch.config import get_settings  # noqa: PLC0415
    from airwatch.logutil import configure  # noqa: PLC0415
    from airwatch.storage import S3Store  # noqa: PLC0415
    from airwatch.training.tracking import DB_PATH, run_exists  # noqa: PLC0415

    parser = argparse.ArgumentParser(description="Promote a model or back up the logbook.")
    sub = parser.add_subparsers(dest="command", required=True)
    up = sub.add_parser("promote", help="store a model and point production at it")
    up.add_argument("--model-file", type=Path, required=True)
    up.add_argument("--method", required=True)
    up.add_argument("--run-id", required=True)
    up.add_argument("--apply", action="store_true")
    back = sub.add_parser("backup", help="copy data/mlflow/mlflow.db to the private bucket")
    back.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    configure()

    settings = get_settings()
    session = boto3.Session(profile_name=settings.aws_profile, region_name=settings.aws_region)
    store = S3Store(session.client("s3"), settings.data_bucket)
    if args.command == "backup":
        key = backup_tracking(store, DB_PATH, apply=args.apply)
        log.info("backup %s: %s", "written" if args.apply else "dry run", key)
        return 0
    if not run_exists(DB_PATH, args.run_id):
        log.error("run_missing: the run is not in %s", DB_PATH.as_posix())
        return 1
    out = promote(
        store,
        args.model_file.read_bytes(),
        method=args.method,
        mlflow_run_id=args.run_id,
        now=lambda: datetime.now(UTC),
        apply=args.apply,
    )
    log.info("promotion %s: %s", "written" if out.applied else "dry run", out.pointer["model_key"])
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

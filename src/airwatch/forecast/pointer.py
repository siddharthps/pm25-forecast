"""The model pointer the daily run reads (#23, T17; D-066).

`models/production.json` in the private bucket names the promoted model file, its SHA-256, the
feature version it was trained on, the variant, its MLflow run and when it was promoted. The
daily run never talks to MLflow: it reads the pointer, checks it, and checks the file's SHA-256.

- No pointer: no model (persistence), unless a model is required (from T23).
- Any problem refuses the run with a `PointerError`: a malformed pointer, another feature version,
  a missing model file, or a file whose SHA-256 differs. Messages name keys and rules; a model
  key holds its own SHA-256 (content-addressed), but never the hash of a file that failed.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

from airwatch.errors import ReportableError
from airwatch.features.build import FEATURES_VERSION

if TYPE_CHECKING:
    from airwatch.forecast.record import Store

__all__ = [
    "MODEL_PREFIX",
    "POINTER_KEY",
    "POINTER_VERSION",
    "Pointer",
    "PointerError",
    "load_model",
    "parse_pointer",
]

POINTER_KEY = "models/production.json"
POINTER_VERSION = 1
MODEL_PREFIX = "models/promoted/"
FIELDS = frozenset(
    {
        "version",
        "model_key",
        "sha256",
        "features_version",
        "method",
        "mlflow_run_id",
        "promoted_at_utc",
    }
)
_SHA256 = re.compile(r"[0-9a-f]{64}")


class PointerError(ReportableError):
    """The model pointer or its model file can't be trusted, so the run refuses."""


@dataclass(frozen=True)
class Pointer:
    model_key: str
    sha256: str
    features_version: str
    method: str
    mlflow_run_id: str
    promoted_at_utc: str


def _invalid(why: str) -> PointerError:
    return PointerError(f"pointer_invalid: {why}")


def _text(body: dict[str, Any], field: str) -> str:
    value = body[field]
    if not isinstance(value, str) or not value:
        raise _invalid(f"{field} must be a non-empty string")
    return value


def _utc_stamp(value: str) -> None:
    if not value.endswith("Z"):
        raise _invalid("promoted_at_utc must be UTC with a Z")
    try:
        datetime.fromisoformat(value)
    except ValueError as exc:
        raise _invalid("promoted_at_utc is not a timestamp") from exc


def parse_pointer(raw: bytes) -> Pointer:
    """The pointer, checked field by field; its feature version must be this code's."""
    try:
        body = json.loads(raw)
    except ValueError as exc:
        raise _invalid("not JSON") from exc
    if not isinstance(body, dict):
        raise _invalid("not an object")
    if set(body) != FIELDS:
        raise _invalid("fields differ from version 1's")
    if body["version"] != POINTER_VERSION:
        raise _invalid("version is not 1")
    sha = _text(body, "sha256")
    if not _SHA256.fullmatch(sha):
        raise _invalid("sha256 must be 64 lowercase hex digits")
    key = _text(body, "model_key")
    if not key.startswith(MODEL_PREFIX):
        raise _invalid(f"model_key must be under {MODEL_PREFIX}")
    stamp = _text(body, "promoted_at_utc")
    _utc_stamp(stamp)
    pointer = Pointer(
        model_key=key,
        sha256=sha,
        features_version=_text(body, "features_version"),
        method=_text(body, "method"),
        mlflow_run_id=_text(body, "mlflow_run_id"),
        promoted_at_utc=stamp,
    )
    if pointer.features_version != FEATURES_VERSION:
        raise PointerError(
            f"pointer_features_mismatch: trained on {pointer.features_version}, "
            f"the code builds {FEATURES_VERSION}"
        )
    return pointer


def load_model(private: Store, *, required: bool) -> tuple[Pointer, bytes] | None:
    """The promoted model and its pointer, or None when there is none and none is required."""
    raw = private.get(POINTER_KEY)
    if raw is None:
        if required:
            raise PointerError(f"pointer_missing: {POINTER_KEY} is required and absent")
        return None
    pointer = parse_pointer(raw)
    data = private.get(pointer.model_key)
    if data is None:
        raise PointerError(f"pointer_model_missing: {pointer.model_key}")
    if hashlib.sha256(data).hexdigest() != pointer.sha256:
        raise PointerError(f"pointer_hash_mismatch: {pointer.model_key} differs from the pointer")
    return pointer, data

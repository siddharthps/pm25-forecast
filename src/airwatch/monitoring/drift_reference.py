"""The drift rule's frozen reference: the rows the thresholds were calibrated against (#234; D-088).

The weekly report compares the last 28 days of kept rows with the same season of the
development years (D-086). The calibration drew that season from `SOURCE`, the 2009 to 2024
feature table, so the live reference is that table's development rows with every numeric input
present (`drift.complete_rows`), cut to the day and the drift columns. No 2025 row is in it
(D-008).

It lives in the private bucket under `models/`, which the pipeline role may only read, and the
owner's PC writes (D-066). `drift_reference.json` holds its sha256, its source table's sha256
(the same one `drift_thresholds.json` names) and its row and day counts. The weekly job reads
the file only if its bytes hash to that sha256.

    uv run python -m airwatch.monitoring.drift_reference --record   # writes the JSON (reads only)
    AWS_PROFILE=pm25 uv run python -m airwatch.monitoring.drift_reference   # dry run
    AWS_PROFILE=pm25 uv run python -m airwatch.monitoring.drift_reference --apply   # uploads once
"""

import argparse
import hashlib
import io
import json
import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pandas as pd

from airwatch.features.history import DEV_LAST
from airwatch.forecast.record import Store
from airwatch.monitoring import drift
from airwatch.monitoring.drift import DriftRuleError

__all__ = [
    "RECORD_FILE",
    "REFERENCE_KEY",
    "SOURCE",
    "build",
    "decode",
    "digest",
    "encode",
    "frozen_sha",
    "frozen_source_sha",
    "load_reference",
    "record_for",
    "upload",
]

REFERENCE_KEY = "models/drift/reference.parquet"
RECORD_FILE = Path(__file__).with_name("drift_reference.json")
SOURCE = Path("data/features/dev-2009-2024.parquet")
DECISION = "D-088"
MADE_BY = "python -m airwatch.monitoring.drift_reference --record"

log = logging.getLogger(__name__)


def build(table: pd.DataFrame) -> pd.DataFrame:
    """The development rows with every numeric drift input, cut to the day and drift columns."""
    days = pd.to_datetime(table["target_day"]).dt.date
    kept = drift.complete_rows(table[days <= DEV_LAST])
    return kept[["target_day", *drift.DRIFT_COLUMNS]].reset_index(drop=True)


def encode(reference: pd.DataFrame) -> bytes:
    buffer = io.BytesIO()
    reference.to_parquet(buffer, index=False)
    return buffer.getvalue()


def decode(data: bytes) -> pd.DataFrame:
    return pd.read_parquet(io.BytesIO(data))


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def frozen_sha(path: Path = RECORD_FILE) -> str:
    """The committed reference's sha256."""
    sha: str = json.loads(path.read_text(encoding="utf-8"))["sha256"]
    return sha


def frozen_source_sha(path: Path = drift.THRESHOLDS_FILE) -> str:
    """The sha256 of the table the thresholds were calibrated on."""
    sha: str = json.loads(path.read_text(encoding="utf-8"))["inputs"][SOURCE.name]
    return sha


def record_for(source_sha: str, data: bytes, reference: pd.DataFrame) -> dict[str, Any]:
    """The committed record of `data`, refused unless built from the thresholds' own table."""
    if source_sha != frozen_source_sha():
        raise DriftRuleError(f"{SOURCE.name} is not the table the thresholds were calibrated on")
    return {
        "decision": DECISION,
        "made_by": MADE_BY,
        "key": REFERENCE_KEY,
        "source": {SOURCE.name: source_sha},
        "sha256": digest(data),
        "rows": len(reference),
        "days": int(reference["target_day"].nunique()),
    }


def load_reference(store: Store, *, sha: str) -> pd.DataFrame:
    """The stored reference, refused if missing or not the frozen bytes."""
    data = store.get(REFERENCE_KEY)
    if data is None:
        raise DriftRuleError(f"the drift reference is missing ({REFERENCE_KEY})")
    if digest(data) != sha:
        raise DriftRuleError(f"the drift reference at {REFERENCE_KEY} isn't the frozen one")
    return decode(data)


def upload(store: Store, data: bytes, *, sha: str, apply: bool) -> str:
    """Put the reference in the private bucket once; a dry run unless `apply`."""
    if digest(data) != sha:
        raise DriftRuleError("the reference built here isn't the frozen one (drift_reference.json)")
    stored = store.get(REFERENCE_KEY)
    if stored is not None:
        if stored != data:
            raise DriftRuleError(f"{REFERENCE_KEY} holds a different reference")
        return "already there"
    if not apply:
        return "would upload"
    if not store.create_if_absent(REFERENCE_KEY, data):
        raise DriftRuleError(f"{REFERENCE_KEY} was written by another run meanwhile")
    return "uploaded"


def main(argv: Sequence[str] | None = None) -> int:  # pragma: no cover  (real edges only)
    import boto3  # noqa: PLC0415

    from airwatch.config import get_settings  # noqa: PLC0415
    from airwatch.logutil import configure  # noqa: PLC0415
    from airwatch.storage import S3Store  # noqa: PLC0415

    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--record", action="store_true", help="write drift_reference.json")
    action.add_argument("--apply", action="store_true", help="upload (default: dry run)")
    args = parser.parse_args(argv)
    configure()
    source = SOURCE.read_bytes()
    reference = build(pd.read_parquet(io.BytesIO(source)))
    data = encode(reference)
    if args.record:
        record = record_for(digest(source), data, reference)
        RECORD_FILE.write_bytes((json.dumps(record, indent=2) + "\n").encode("utf-8"))
        log.info("wrote %s: %d rows, %d days", RECORD_FILE.name, record["rows"], record["days"])
        return 0
    settings = get_settings()
    session = boto3.Session(profile_name=settings.aws_profile, region_name=settings.aws_region)
    store = S3Store(session.client("s3"), settings.data_bucket)
    log.info("%s: %s", REFERENCE_KEY, upload(store, data, sha=frozen_sha(), apply=args.apply))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

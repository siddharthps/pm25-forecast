"""The frozen climatology table for the live baseline (#278, T25a; D-097).

The page's live record compares the forecast with all three baselines (D-044, D-097). Climatology
there is a lookup in one table, built **once** from the 2009-2024 rows (D-008's training period)
by `baselines.climatology` itself: every monitor on every day of 2024, a leap year, so each of
the 366 calendar places is CV's own value. Live and CV can't define it twice, and 2025 is never
read (`split.require_dev`).

The table is committed beside this module with the sha256 of its values, checked on every load,
so a hand edit is refused. It is never rebuilt after a live result: `save` refuses an existing
file.

    AWS_PROFILE=pm25 uv run python -m airwatch.training.climatology_table
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pandas as pd

from airwatch.errors import ReportableError
from airwatch.features.history import DEV_FIRST, DEV_LAST, TABLE_NAME
from airwatch.training.baselines import CALENDAR_PLACES, WINDOW_DAYS, calendar_place, climatology
from airwatch.training.split import require_dev

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = [
    "DECISION",
    "TABLE_FILE",
    "ClimatologyTableError",
    "build",
    "load",
    "lookup",
    "record_for",
    "save",
    "values_sha",
]

DECISION = "D-097"
TABLE_FILE = Path(__file__).with_name("climatology_table.json")
LEAP_YEAR = 2024

Values = dict[str, list[float]]


class ClimatologyTableError(ReportableError):
    """The table can't be built, saved or trusted; the message names the rule and counts."""


def _every_place() -> list[date]:
    first = date(LEAP_YEAR, 1, 1)
    return [first + timedelta(days=i) for i in range(CALENDAR_PLACES)]


def build(table: pd.DataFrame, sites: Sequence[str]) -> Values:
    """Each listed monitor's climatology at every calendar place, from `table`'s labelled rows."""
    require_dev(table["target_day"])
    days = _every_place()
    valid = pd.DataFrame(
        {
            "site_id": [s for s in sites for _ in days],
            "target_day": [d for _ in sites for d in days],
        }
    )
    out = climatology(table, valid).to_numpy().reshape(len(sites), CALENDAR_PLACES)
    blank = pd.isna(out)
    if blank.any():
        raise ClimatologyTableError(
            f"blank_places: {int(blank.any(axis=1).sum())} monitor(s), "
            f"{int(blank.sum())} place(s) without a label within {WINDOW_DAYS} days"
        )
    return {site: out[i].tolist() for i, site in enumerate(sites)}


def values_sha(values: Values) -> str:
    """The sha256 of the values in one canonical form."""
    text = json.dumps(values, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def record_for(values: Values, *, source_sha: str) -> dict[str, Any]:
    """The file's content: its rule, its source table's sha256 and its values' sha256."""
    return {
        "decision": DECISION,
        "made_by": "python -m airwatch.training.climatology_table",
        "source": {TABLE_NAME: source_sha},
        "years": [DEV_FIRST.year, DEV_LAST.year],
        "window_days": WINDOW_DAYS,
        "calendar_places": CALENDAR_PLACES,
        "sha256": values_sha(values),
        "values": values,
    }


def save(path: Path, record: dict[str, Any]) -> None:
    """Write the table once; an existing file is never replaced (frozen, D-097)."""
    data = (json.dumps(record, indent=1, sort_keys=True) + "\n").encode("utf-8")
    try:
        with path.open("xb") as f:
            f.write(data)
    except FileExistsError:
        raise ClimatologyTableError(f"already_frozen: {path.name} exists") from None


def load(path: Path = TABLE_FILE) -> Values:
    """The committed values, refused if edited or any monitor's row isn't 366 places long."""
    record = json.loads(path.read_text(encoding="utf-8"))
    values: Values = record["values"]
    if values_sha(values) != record["sha256"]:
        raise ClimatologyTableError(f"sha256_mismatch: {path.name}")
    short = sum(len(row) != CALENDAR_PLACES for row in values.values())
    if short:
        raise ClimatologyTableError(f"wrong_length: {short} monitor(s) not {CALENDAR_PLACES} long")
    return values


def lookup(values: Values, site_id: str, day: date) -> float | None:
    """`site_id`'s climatology for `day`; None for a monitor not in the table."""
    row = values.get(site_id)
    if row is None:
        return None
    return row[int(calendar_place(pd.Series([day]))[0])]


def main() -> int:  # pragma: no cover  (pure wiring: run once, save refuses a rerun)
    import boto3  # noqa: PLC0415

    from airwatch.config import get_settings  # noqa: PLC0415
    from airwatch.features.history import OUT_DIR  # noqa: PLC0415
    from airwatch.logutil import configure  # noqa: PLC0415
    from airwatch.observations.sites import TRAINING_SITES  # noqa: PLC0415
    from airwatch.storage import S3Store  # noqa: PLC0415
    from airwatch.training.run_cv import load_labels  # noqa: PLC0415

    configure()
    settings = get_settings()
    session = boto3.Session(profile_name=settings.aws_profile, region_name=settings.aws_region)
    store = S3Store(session.client("s3"), settings.data_bucket)
    source = OUT_DIR / TABLE_NAME
    features = pd.read_parquet(source, columns=["site_id", "target_day"])
    table = features.merge(
        load_labels(store, settings.city_tz), on=["site_id", "target_day"], how="left"
    )
    values = build(table, TRAINING_SITES)
    sha = hashlib.sha256(source.read_bytes()).hexdigest()
    save(TABLE_FILE, record_for(values, source_sha=sha))
    print(f"{TABLE_FILE.name}: {len(values)} monitors, sha256 {values_sha(values)[:12]}")  # noqa: T201
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

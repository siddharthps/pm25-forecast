"""The drill flag: one drift flag file under `reports/flags/drill/`, for the relay's test (#236).

Success criterion 8 asks for a test flag sent end to end. This writes a drift flag shaped
exactly like the weekly run's (`weekly.flag_body`), at the weekly run's key with `drill/` after
`reports/flags/`. The watchdog relays it at its next check like a real flag: DRILL in its email,
`[DRILL]` in its issue's title, its markers under its own path, so it can't use up a real
flag's (D-089). Its one column is named `drill`, which no input is.

It is created once: a second drill for the same week writes nothing (pick another
`--run-day`). A dry run unless given `--apply`.

    AWS_PROFILE=pm25 uv run python -m airwatch.monitoring.drill            # dry run
    AWS_PROFILE=pm25 uv run python -m airwatch.monitoring.drill --apply    # writes it
"""

import argparse
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime

from airwatch.config import Settings
from airwatch.forecast.record import Store
from airwatch.monitoring import flags, weekly
from airwatch.timeutil import ISSUE_TZ

__all__ = ["COLUMN", "DrillOutcome", "key", "write"]

log = logging.getLogger(__name__)

COLUMN = "drill"
FOLDER = f"{flags.PREFIX}drill/"


@dataclass(frozen=True)
class DrillOutcome:
    key: str
    body: bytes
    exists: bool
    written: bool


def key(run_day: date) -> str:
    """The weekly run's flag key for that day, inside the drill folder."""
    return FOLDER + weekly.flag_key(run_day).removeprefix(flags.PREFIX)


def write(store: Store, *, run_day: date, written_at: datetime, apply: bool) -> DrillOutcome:
    """The drill flag for `run_day`, written once with `apply`; a dry run writes nothing."""
    summary = {"run_day": run_day.isoformat(), "drifted": [COLUMN], "decision": weekly.RULE}
    body = weekly.encode(weekly.flag_body(summary, written_at))
    target = key(run_day)
    if not apply:
        return DrillOutcome(target, body, exists=store.get(target) is not None, written=False)
    written = store.create_if_absent(target, body)
    return DrillOutcome(target, body, exists=True, written=written)


def _real_store(settings: Settings) -> Store:  # pragma: no cover  (real AWS only)
    import boto3  # noqa: PLC0415

    from airwatch.storage import S3Store  # noqa: PLC0415

    session = boto3.Session(profile_name=settings.aws_profile, region_name=settings.aws_region)
    return S3Store(session.client("s3"), settings.data_bucket)


def main(argv: Sequence[str] | None = None) -> int:  # pragma: no cover  (real edges only)
    from airwatch.config import get_settings  # noqa: PLC0415
    from airwatch.logutil import configure  # noqa: PLC0415

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-day", type=date.fromisoformat, help="default: today in Chicago")
    parser.add_argument("--apply", action="store_true", help="write it (default: a dry run)")
    args = parser.parse_args(argv)
    configure()
    now = datetime.now(UTC)
    day = args.run_day or now.astimezone(ISSUE_TZ).date()
    out = write(_real_store(get_settings()), run_day=day, written_at=now, apply=args.apply)
    if out.written:
        log.info("drill: wrote %s; the watchdog's next check relays it", out.key)
    elif out.exists:
        log.warning("drill: %s already exists; pick another --run-day for a new drill", out.key)
    else:
        log.info("drill (dry run): would write %s:\n%s", out.key, out.body.decode())
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

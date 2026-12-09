"""The weekly drift job: the day, the edges, the frozen inputs and the minutes (#234; D-088).

This is what the weekly Prefect flow calls. It builds the real edges (S3 through the run's
federated AWS credentials) unless a test hands in fakes, then:

1. reads the frozen thresholds (`drift_thresholds.json`) and the frozen reference from the
   private bucket, refused unless its bytes hash to `drift_reference.json`'s sha256;
2. runs the week's check (`weekly.run`): recorded, flagged, then published, or a dry run;
3. always files the run's minutes, even when a step fails, before the failure is re-raised.
   A local run has no Prefect run ID, and files none.

The run day is the issue zone's date of the run (America/Chicago, as the schedule), so the
Monday 07:00 run's window ends that Monday. A failure from someone else's code is re-raised as
`DriftJobFailedError`, naming only the run day and the error's type (#86, D-055).

    AWS_PROFILE=pm25 uv run python -m airwatch.monitoring.drift_job   # dry run on the real data
    ... drift_job --html data/reports/drift/<day>.html   # and save the report it built (#236)
"""

import argparse
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from airwatch.config import Settings
from airwatch.errors import ReportableError
from airwatch.forecast.record import Store
from airwatch.monitoring import drift, drift_reference, weekly
from airwatch.monitoring.compute import Usage, log_usage, record_run
from airwatch.timeutil import ISSUE_TZ, ensure_utc

__all__ = ["DriftJobFailedError", "DriftOutcome", "drift_job"]

log = logging.getLogger(__name__)


class DriftJobFailedError(ReportableError):
    """A step failed in someone else's code: the run day and the error's type, never its message."""


class DriftHtmlError(ReportableError):
    """`--html` refused: by the rule it breaks, and the path it was given (#236)."""


LOCAL_ROOT = "data"


def _check_html_path(path: Path, *, publish: bool) -> Path:
    """The local save's path, refused unless a dry run's new `.html` file inside `data/`."""
    if publish:
        raise DriftHtmlError("--html: only with a dry run")
    if path.suffix != ".html":
        raise DriftHtmlError("--html: must end in .html")
    root = (Path.cwd() / LOCAL_ROOT).resolve()
    resolved = (Path.cwd() / path).resolve()
    if not resolved.is_relative_to(root):
        raise DriftHtmlError(f"--html: must be inside {LOCAL_ROOT}/")
    if resolved.exists():
        raise DriftHtmlError(f"--html: {path} already exists")
    return resolved


def _save_html(path: Path, outcome: weekly.WeeklyOutcome) -> None:
    """The built report to its new file: a short week builds none, a recorded week none again."""
    run_day = outcome.summary["run_day"]
    if outcome.summary["status"] == "short":
        raise DriftHtmlError(f"--html: {run_day} is short; no report was built")
    if outcome.html is None:
        raise DriftHtmlError(
            f"--html: {run_day} is already recorded; its report is in the private bucket"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as file:
        file.write(outcome.html)
    log.info("drift %s: report saved locally (%d bytes)", run_day, len(outcome.html))


@dataclass(frozen=True)
class DriftOutcome:
    weekly: weekly.WeeklyOutcome
    usage: Usage | None


def _real_stores(settings: Settings) -> tuple[Store, Store]:  # pragma: no cover  (real AWS only)
    import boto3  # noqa: PLC0415

    from airwatch.storage import S3Store  # noqa: PLC0415

    session = boto3.Session(profile_name=settings.aws_profile, region_name=settings.aws_region)
    client = session.client("s3")
    return S3Store(client, settings.data_bucket), S3Store(client, settings.public_bucket)


def _log_outcome(summary: dict[str, Any]) -> None:
    info = summary["window"]
    head = f"drift {summary['run_day']}: {summary['status']}, {info['days']} of "
    head += f"{drift.WINDOW_DAYS} days"
    if summary["status"] == "short":
        log.warning("%s (needs %d); not scored", head, drift.MIN_DAYS)
        return
    columns = summary["drifted"]
    count = f"{len(columns)} of {len(drift.DRIFT_COLUMNS)} columns drifted"
    if summary["flag"]:
        log.warning("%s, %s (%s), FLAG", head, count, ", ".join(columns))
    else:
        log.info("%s, %s, no flag", head, count)


def drift_job(  # noqa: PLR0913  (each argument is one injected edge or the run's context)
    settings: Settings,
    *,
    run_id: str | None,
    scheduled_start: datetime,
    publish: bool,
    run_day: date | None = None,
    stores: tuple[Store, Store] | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    build: weekly.Build = weekly.evidently_build,
    reference_sha: str | None = None,
    html_path: Path | None = None,
) -> DriftOutcome:
    """The week's drift check (a dry run unless `publish`), then this run's minutes.

    With `html_path`, a dry run also saves the report it built to that new local file.
    """
    target = None if html_path is None else _check_html_path(html_path, publish=publish)
    day = run_day
    try:
        day = run_day or ensure_utc(now()).astimezone(ISSUE_TZ).date()
        private, public = stores if stores is not None else _real_stores(settings)
        usage = None
        try:
            sha = reference_sha or drift_reference.frozen_sha()
            outcome = weekly.run(
                private,
                public,
                run_day=day,
                reference=drift_reference.load_reference(private, sha=sha),
                thresholds=drift.load_thresholds(),
                build=build,
                written_at=now(),
                write=publish,
            )
            _log_outcome(outcome.summary)
            if target is not None:
                _save_html(target, outcome)
        finally:
            if run_id is not None:
                usage = record_run(private, run_id, scheduled_start, now())
                log_usage(usage)
        return DriftOutcome(weekly=outcome, usage=usage)
    except ReportableError:
        raise
    except Exception as exc:
        prefix = f"{day}: " if day is not None else ""
        raise DriftJobFailedError(f"{prefix}weekly drift failed: {type(exc).__name__}") from None


def main(argv: Sequence[str] | None = None) -> int:  # pragma: no cover  (real edges only)
    from airwatch.config import get_settings  # noqa: PLC0415
    from airwatch.logutil import configure  # noqa: PLC0415

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-day", type=date.fromisoformat, help="default: today in Chicago")
    parser.add_argument(
        "--html", type=Path, help="also save the built report to this new file in data/"
    )
    args = parser.parse_args(argv)
    configure()
    drift_job(
        get_settings(),
        run_id=None,
        scheduled_start=datetime.now(UTC),
        publish=False,
        run_day=args.run_day,
        html_path=args.html,
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

"""The scheduled job: rows, forecast, scores, flags, CAMS, then the minutes (D-040, D-053, D-087).

This is what the Prefect flow calls. It builds the real edges (S3 through the run's federated AWS
credentials, AirNow's public hourly files, live GFS) unless a test hands in fakes, and then:

0. keeps the target day's feature rows, built at issue time (D-083, #211). A failure here is
   logged by type and held: the run goes on, and fails after its last step;
1. runs the forecast (recorded and published once). A promoted model reads this morning's rows;
   without them, or if its forecast fails, the day issues persistence (D-084) and the run fails
   after its last step (`ModelFallbackError`), so the page still gets a forecast;
2. scores every settled day not yet scored, and rebuilds `history.json` so the new scores go
   public. That happens even if a day failed to score, so the others still appear. Scoring comes
   after the forecast, so a scoring failure can never stop or undo that morning's forecast.
   `track.json` (D-097) is rebuilt next; a failure there is logged by type and held, and the
   run fails after its last step;
2b. judges the retrain rule and notes a failed scoring, as create-once files the watchdog relays
   (D-087, #233). A failure here is logged by type and held: the run goes on, and fails after
   its last step. A day that failed to score still fails the run after the last step, as before;
3. saves CAMS's forecast for the target day as issued (#78), even if scoring failed; a failure
   here is logged by type and fails the run, after the forecast and scores are done;
4. always files the run's minutes, even when a step fails, before the failure is re-raised.

A failure from someone else's code (pandas, botocore, httpx) is re-raised as `JobFailedError`,
naming only the target day and the error's type, with the original detached (`from None`), so
neither Prefect's log nor its traceback quotes a cell, a key or a URL (#86, D-055). Our own
`ReportableError`s pass through unchanged. Either way the run ends Failed.
"""

import logging
from collections.abc import Callable, Iterable
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pandas as pd

from airwatch.config import Settings
from airwatch.errors import ReportableError
from airwatch.features.daily import DayOutcome, FetchWeather, keep_day
from airwatch.forecast.model import ModelFallbackError, Serve
from airwatch.forecast.publish import publish_history
from airwatch.forecast.run import RunOutcome, latest_target_day, run_daily
from airwatch.forecast.track import publish_track
from airwatch.monitoring import flags as monitoring_flags
from airwatch.monitoring.compute import Usage, log_usage, record_run
from airwatch.monitoring.score import ScoreOutcome, ScoringError, score_due_collect
from airwatch.observations.sites import TRAINING_SITES
from airwatch.storage import S3Store
from airwatch.training.sequence import load_model_file
from airwatch.weather.cams_save import FetchCams, SaveOutcome, save_cams

__all__ = ["JobFailedError", "JobOutcome", "daily_job"]

log = logging.getLogger(__name__)

FetchDay = Callable[[date], tuple[pd.DataFrame, dict[str, int]]]


class JobFailedError(ReportableError):
    """A step failed in someone else's code: the day and the error's type, never its message."""


@dataclass(frozen=True)
class JobOutcome:
    run: RunOutcome
    usage: Usage
    scores: tuple[ScoreOutcome, ...] = ()
    flags: monitoring_flags.FlagsOutcome | None = None
    cams: SaveOutcome | None = None
    rows: DayOutcome | None = None


def _real_s3(settings: Settings) -> Any:
    import boto3  # noqa: PLC0415

    session = boto3.Session(profile_name=settings.aws_profile, region_name=settings.aws_region)
    return session.client("s3")


def _real_fetch(settings: Settings, stack: ExitStack, sites: Iterable[str]) -> FetchDay:
    import httpx  # noqa: PLC0415

    from airwatch.observations.airnow import fetch_local_day  # noqa: PLC0415

    client = stack.enter_context(httpx.Client(timeout=60))
    wanted = tuple(sites)
    return lambda d: fetch_local_day(client, d, settings.city_tz, wanted)


def _real_cams(settings: Settings, stack: ExitStack, now: Callable[[], datetime]) -> FetchCams:
    import httpx  # noqa: PLC0415

    from airwatch.weather.cams import CamsQuery, fetch_live  # noqa: PLC0415

    client = stack.enter_context(httpx.Client(timeout=60))
    return lambda site, target: fetch_live(
        client, CamsQuery.live_for(site, target, settings.city_tz), now=now
    )


def _real_gfs(stack: ExitStack, now: Callable[[], datetime]) -> FetchWeather:
    import httpx  # noqa: PLC0415

    from airwatch.weather.openmeteo import Query, Source, fetch_live  # noqa: PLC0415

    client = stack.enter_context(httpx.Client(timeout=60))
    return lambda site, target: fetch_live(
        client,
        Query.for_site(Source.GFS_LIVE, site, target, target + timedelta(days=1)),
        now=now,
    )


def _keep_rows_logged(target: date, **kwargs: Any) -> tuple[DayOutcome | None, Exception | None]:
    """The day's rows, or the failure, logged by type and held for the end of the run."""
    try:
        outcome = keep_day(target, **kwargs)
    except Exception as exc:
        log.error("%s: feature rows failed (%s)", target, type(exc).__name__)
        return None, exc
    log.info("%s: feature rows %s", target, outcome.status)
    return outcome, None


def _save_cams_logged(target: date, **kwargs: Any) -> SaveOutcome:
    try:
        outcome = save_cams(target, **kwargs)
    except Exception as exc:
        log.error("%s: CAMS save failed (%s)", target, type(exc).__name__)
        raise
    log.info("%s: CAMS %s", target, outcome.status)
    return outcome


def _publish_track_logged(public: S3Store, private: S3Store) -> Exception | None:
    """track.json (D-097) from the scores; a failure is logged by type and raised after CAMS."""
    try:
        publish_track(public, private)
    except Exception as exc:
        log.error("track.json failed (%s)", type(exc).__name__)
        return exc
    return None


def _check_flags_logged(
    target: date, **kwargs: Any
) -> tuple[monitoring_flags.FlagsOutcome | None, Exception | None]:
    try:
        outcome = monitoring_flags.check(target=target, **kwargs)
    except Exception as exc:
        log.error("%s: flags failed (%s)", target, type(exc).__name__)
        return None, exc
    log.info(
        "%s: retrain rule judged through %s, %d flag(s), %d file(s) written",
        target,
        outcome.settled_through,
        len(outcome.retrain),
        len(outcome.written),
    )
    return outcome, None


def daily_job(  # noqa: PLR0913  (each argument is one injected edge or the run's context)
    settings: Settings,
    *,
    run_id: str,
    scheduled_start: datetime,
    publish: bool,
    target_day: date | None = None,
    s3: Any = None,
    fetch_day: FetchDay | None = None,
    fetch_cams: FetchCams | None = None,
    fetch_history: FetchDay | None = None,
    fetch_weather: FetchWeather | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    sites: Iterable[str] = TRAINING_SITES,
    serve: Serve = load_model_file,
) -> JobOutcome:
    """Forecast, score, save CAMS (dry runs unless `publish`), then file this run's minutes."""
    target: date | None = target_day
    try:
        target = target_day or latest_target_day(now())
        return _run(
            settings,
            target,
            run_id=run_id,
            scheduled_start=scheduled_start,
            publish=publish,
            s3=s3,
            fetch_day=fetch_day,
            fetch_cams=fetch_cams,
            fetch_history=fetch_history,
            fetch_weather=fetch_weather,
            now=now,
            sites=sites,
            serve=serve,
        )
    except ReportableError:
        raise
    except Exception as exc:
        day = f"{target}: " if target is not None else ""
        raise JobFailedError(f"{day}daily job failed: {type(exc).__name__}") from None


def _run(  # noqa: PLR0913  (daily_job's arguments, with the target day settled)
    settings: Settings,
    target: date,
    *,
    run_id: str,
    scheduled_start: datetime,
    publish: bool,
    s3: Any,
    fetch_day: FetchDay | None,
    fetch_cams: FetchCams | None,
    fetch_history: FetchDay | None,
    fetch_weather: FetchWeather | None,
    now: Callable[[], datetime],
    sites: Iterable[str],
    serve: Serve,
) -> JobOutcome:
    client = s3 if s3 is not None else _real_s3(settings)
    private = S3Store(client, settings.data_bucket)
    public = S3Store(client, settings.public_bucket)
    wanted = tuple(sites)
    with ExitStack() as stack:
        fetch = fetch_day if fetch_day is not None else _real_fetch(settings, stack, wanted)
        cams_fetch = fetch_cams if fetch_cams is not None else _real_cams(settings, stack, now)
        history = fetch_history if fetch_history is not None else fetch
        weather = fetch_weather if fetch_weather is not None else _real_gfs(stack, now)
        try:
            rows, rows_failed = _keep_rows_logged(
                target,
                fetch_day=history,
                fetch_weather=weather,
                store=private,
                sites=wanted,
                tz=settings.city_tz,
                now=now,
                write=publish,
            )
            run = run_daily(
                target,
                fetch_day=fetch,
                private=private,
                public=public,
                now=now,
                tz=settings.city_tz,
                sites=wanted,
                publish=publish,
                model_required=settings.model_required,
                feature_rows=rows.rows if rows is not None else None,
                serve=serve,
            )
            track_failed: Exception | None = None
            try:
                at = now()
                try:
                    scores, failures = score_due_collect(
                        fetch_day=fetch,
                        private=private,
                        sites=wanted,
                        now=lambda: at,
                        write=publish,
                    )
                finally:
                    if publish:
                        publish_history(public, private)
                        track_failed = _publish_track_logged(public, private)
                flags, flags_failed = _check_flags_logged(
                    target,
                    private=private,
                    now=at,
                    failures=failures,
                    written_at=now(),
                    write=publish,
                )
            finally:
                cams = _save_cams_logged(
                    target,
                    fetch_cams=cams_fetch,
                    private=private,
                    sites=wanted,
                    tz=settings.city_tz,
                    now=now,
                    write=publish,
                )
            if failures:
                raise ScoringError.of(failures)
            if rows_failed is not None:
                raise rows_failed
            if run.fallback is not None:
                raise ModelFallbackError(
                    f"{target}: the model's forecast fell back to persistence ({run.fallback})"
                )
            if flags_failed is not None:
                raise flags_failed
            if track_failed is not None:
                raise track_failed
        finally:
            usage = record_run(private, run_id, scheduled_start, now())
            log_usage(usage)
    log.info("%s: %s", target, run.status)
    return JobOutcome(run=run, usage=usage, scores=tuple(scores), cams=cams, rows=rows, flags=flags)

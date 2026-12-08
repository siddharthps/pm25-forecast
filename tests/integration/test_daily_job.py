"""The scheduled job: the forecast, scores, CAMS as issued, then the compute ledger.

moto stands in for both buckets; AirNow is a fake fetch; the clock is frozen (#15, T8; D-040).
"""

import hashlib
import json
import logging
import re
import traceback
from collections.abc import Iterator
from contextlib import nullcontext
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import boto3
import pandas as pd
import pytest
from moto import mock_aws

from airwatch.config import Settings
from airwatch.features.build import FEATURES_VERSION
from airwatch.features.daily import daily_rows, decode_rows, rows_key
from airwatch.forecast.job import JobFailedError, daily_job
from airwatch.forecast.model import ModelFallbackError
from airwatch.forecast.pointer import POINTER_KEY, PointerError
from airwatch.forecast.publish import HISTORY_KEY, LATEST_KEY
from airwatch.forecast.record import record_key, score_key
from airwatch.forecast.run import NoForecastError
from airwatch.monitoring import flags as monitoring_flags
from airwatch.monitoring.compute import (
    MONTHLY_ALERT_MIN,
    MONTHLY_FREE_MIN,
    PREFIX,
    TEARDOWN_PAD_MIN,
    record_run,
)
from airwatch.monitoring.score import ScoringError
from airwatch.observations.schema import concat_hourly
from airwatch.storage import S3Store
from airwatch.timeutil import local_day_window_utc
from airwatch.weather.cams_save import cams_key
from tests.process_zone import process_zone
from tests.unit.forecast.fakes import (
    ISSUE_AT,
    PHOENIX,
    PRIVATE,
    PUBLIC,
    SITES,
    TARGET,
    CamsFetcher,
    FakeServed,
    GfsFetcher,
    HistoryFetcher,
    fetcher,
    object_versions,
    observed_day,
)

RUN = "0f8c2a5e-6a3b-4b9e-9a51-3d2f0c7e1b44"
NOW = ISSUE_AT + timedelta(minutes=4)


@pytest.fixture
def s3() -> Iterator[Any]:
    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        for bucket in (PRIVATE, PUBLIC):
            client.create_bucket(Bucket=bucket)
            client.put_bucket_versioning(
                Bucket=bucket, VersioningConfiguration={"Status": "Enabled"}
            )
        yield client


def _job(  # noqa: PLR0913  (each argument is one injected edge or a setting)
    s3: Any,
    *,
    publish: bool,
    fetch: Any = None,
    run_id: str = RUN,
    cams: CamsFetcher | None = None,
    model_required: bool = False,
    history: Any = None,
    gfs: GfsFetcher | None = None,
    served: FakeServed | None = None,
) -> Any:
    return daily_job(
        Settings(
            _env_file=None,
            data_bucket=PRIVATE,
            public_bucket=PUBLIC,
            model_required=model_required,
        ),
        run_id=run_id,
        scheduled_start=ISSUE_AT,
        publish=publish,
        s3=s3,
        fetch_day=fetch or fetcher(observed_day()),
        fetch_cams=cams or CamsFetcher(),
        fetch_history=history or HistoryFetcher(),
        fetch_weather=gfs or GfsFetcher(),
        now=lambda: NOW,
        sites=SITES,
        serve=lambda _: served or FakeServed(),
    )


def test_a_required_model_without_a_pointer_fails_the_run(s3: Any) -> None:
    """D-066: the setting reaches the forecast; the run fails (and alerts), with no record."""
    with pytest.raises(PointerError, match=r"^pointer_missing:"):
        _job(s3, publish=True, model_required=True)
    assert len(_ledger(s3)) == 1
    assert object_versions(s3, PRIVATE, record_key(TARGET)) == 0
    assert S3Store(s3, PUBLIC).list_keys("") == []


def test_a_pointer_hash_mismatch_fails_the_run_and_publishes_nothing(s3: Any) -> None:
    private = S3Store(s3, PRIVATE)
    sha = hashlib.sha256(b"model").hexdigest()
    key = f"models/promoted/{sha}.bin"
    private.put(key, b"swapped")
    private.put(
        POINTER_KEY,
        json.dumps(
            {
                "version": 1,
                "model_key": key,
                "sha256": sha,
                "features_version": FEATURES_VERSION,
                "method": "ridge",
                "mlflow_run_id": "run",
                "promoted_at_utc": "2026-12-15T18:00:00Z",
            }
        ).encode(),
    )
    with pytest.raises(PointerError, match=r"^pointer_hash_mismatch:"):
        _job(s3, publish=True)
    assert len(_ledger(s3)) == 1
    assert object_versions(s3, PRIVATE, record_key(TARGET)) == 0
    assert S3Store(s3, PUBLIC).list_keys("") == []


def _ledger(s3: Any) -> list[str]:
    return S3Store(s3, PRIVATE).list_keys(PREFIX)


def test_a_scheduled_run_forecasts_publishes_and_logs_its_minutes(s3: Any) -> None:
    """No target day is passed, so the job forecasts the latest one due."""
    outcome = _job(s3, publish=True)
    assert outcome.run.status == "recorded"
    assert outcome.run.record["forecast_date"] == TARGET.isoformat()
    assert object_versions(s3, PRIVATE, record_key(TARGET)) == 1
    assert object_versions(s3, PUBLIC, LATEST_KEY) == 1
    assert outcome.usage.minutes == 4 + TEARDOWN_PAD_MIN
    assert _ledger(s3) == [f"{PREFIX}month=2026-11/run={RUN}.json"]


def test_a_manual_dry_run_writes_only_its_minutes(s3: Any) -> None:
    outcome = _job(s3, publish=False)
    assert outcome.run.status == "dry_run"
    assert object_versions(s3, PRIVATE, record_key(TARGET)) == 0
    assert S3Store(s3, PUBLIC).list_keys("") == []
    assert len(_ledger(s3)) == 1


def test_a_failed_forecast_still_logs_its_minutes_and_then_fails(s3: Any) -> None:
    empty = fetcher(observed_day({SITES[0]: 10, SITES[1]: 10}))
    with pytest.raises(NoForecastError):
        _job(s3, publish=True, fetch=empty)
    assert len(_ledger(s3)) == 1
    assert object_versions(s3, PRIVATE, record_key(TARGET)) == 0


def test_a_prefect_retry_of_the_same_run_acts_once(s3: Any) -> None:
    _job(s3, publish=True)
    again = _job(s3, publish=True)
    assert again.run.status == "already_recorded"
    assert object_versions(s3, PRIVATE, record_key(TARGET)) == 1
    assert len(_ledger(s3)) == 1
    assert again.usage.month_total == again.usage.minutes


def test_a_month_over_the_alert_line_logs_a_warning(
    s3: Any, caplog: pytest.LogCaptureFixture
) -> None:
    earlier = "11111111-2222-4333-8444-555555555555"
    record_run(
        S3Store(s3, PRIVATE), earlier, ISSUE_AT, ISSUE_AT + timedelta(minutes=MONTHLY_ALERT_MIN)
    )
    with caplog.at_level(logging.INFO, logger="airwatch"):
        outcome = _job(s3, publish=False)
    assert outcome.usage.over_alert is True
    assert any(
        r.levelno == logging.WARNING and "OVER THE ALERT LINE" in r.getMessage()
        for r in caplog.records
    )


SCORED_DAY = TARGET
LATER = datetime(2026, 11, 23, 6, 4, tzinfo=ZoneInfo("America/Chicago")).astimezone(UTC)


def _fetch_days(fail: set[date] | None = None) -> Any:
    """AirNow for each day asked; `fail` days raise, like an unreachable AirNow."""

    def fetch(day: date) -> Any:
        if day in (fail or set()):
            raise ConnectionError("AirNow unreachable")
        published = local_day_window_utc(day, PHOENIX)[1] + timedelta(hours=3)
        return observed_day(day=day, available_at=published), {}

    return fetch


def _later_job(
    s3: Any, *, publish: bool, fail: set[date] | None = None, cams: CamsFetcher | None = None
) -> Any:
    return daily_job(
        Settings(_env_file=None, data_bucket=PRIVATE, public_bucket=PUBLIC),
        run_id="22222222-3333-4444-8555-666666666666",
        scheduled_start=LATER,
        publish=publish,
        s3=s3,
        fetch_day=_fetch_days(fail),
        fetch_cams=cams or CamsFetcher(),
        fetch_history=HistoryFetcher(),
        fetch_weather=GfsFetcher(),
        now=lambda: LATER,
        sites=SITES,
    )


def test_the_t_plus_2_run_scores_the_day_and_republishes_history(s3: Any) -> None:
    _job(s3, publish=True)
    outcome = _later_job(s3, publish=True)
    assert outcome.run.record["forecast_date"] == "2026-11-24"
    assert [s.status for s in outcome.scores if s.day == SCORED_DAY] == ["scored"]
    assert object_versions(s3, PRIVATE, score_key(SCORED_DAY)) == 1
    history = json.loads(S3Store(s3, PUBLIC).get(HISTORY_KEY) or b"")
    days = {d["forecast_date"]: d for d in history["days"]}
    assert days["2026-11-21"]["score"]["n_scored"] == len(SITES)
    assert "score" not in days["2026-11-24"]


def test_a_failed_score_fails_the_run_but_never_its_forecast(s3: Any) -> None:
    _job(s3, publish=True)
    with pytest.raises(ScoringError, match="2026-11-21"):
        _later_job(s3, publish=True, fail={SCORED_DAY})
    assert object_versions(s3, PRIVATE, record_key(date(2026, 11, 24))) == 1
    latest = json.loads(S3Store(s3, PUBLIC).get(LATEST_KEY) or b"")
    assert latest["forecast_date"] == "2026-11-24"
    assert object_versions(s3, PRIVATE, score_key(SCORED_DAY)) == 0
    assert len(_ledger(s3)) == 2


def test_a_dry_run_scores_but_writes_no_score(s3: Any) -> None:
    _job(s3, publish=True)
    outcome = _later_job(s3, publish=False)
    assert [s.status for s in outcome.scores if s.day == SCORED_DAY] == ["dry_run"]
    assert object_versions(s3, PRIVATE, score_key(SCORED_DAY)) == 0


def test_a_rerun_scores_nothing_twice(s3: Any) -> None:
    _job(s3, publish=True)
    _later_job(s3, publish=True)
    history_versions = object_versions(s3, PUBLIC, HISTORY_KEY)
    again = _later_job(s3, publish=True)
    assert [s.status for s in again.scores if s.day == SCORED_DAY] == ["already_scored"]
    assert object_versions(s3, PRIVATE, score_key(SCORED_DAY)) == 1
    assert object_versions(s3, PUBLIC, HISTORY_KEY) == history_versions


def test_a_scheduled_run_saves_cams_beside_its_record(s3: Any) -> None:
    cams = CamsFetcher()
    outcome = _job(s3, publish=True, cams=cams)
    assert outcome.cams is not None
    assert outcome.cams.status == "saved"
    assert sorted(cams.calls) == [(site, TARGET) for site in SITES]
    assert object_versions(s3, PRIVATE, cams_key(TARGET)) == 1
    body = json.loads(S3Store(s3, PRIVATE).get(cams_key(TARGET)) or b"")
    assert body["published_before_issue"] is True
    assert S3Store(s3, PUBLIC).get(cams_key(TARGET)) is None


def test_a_dry_run_saves_no_cams(s3: Any) -> None:
    outcome = _job(s3, publish=False)
    assert outcome.cams is not None
    assert outcome.cams.status == "dry_run"
    assert object_versions(s3, PRIVATE, cams_key(TARGET)) == 0


def test_a_cams_failure_fails_the_run_but_never_its_forecast(
    s3: Any, caplog: pytest.LogCaptureFixture
) -> None:
    with (
        caplog.at_level(logging.ERROR, logger="airwatch"),
        pytest.raises(JobFailedError, match="daily job failed: ConnectionError"),
    ):
        _job(s3, publish=True, cams=CamsFetcher(fail=True))
    assert object_versions(s3, PRIVATE, record_key(TARGET)) == 1
    assert object_versions(s3, PUBLIC, LATEST_KEY) == 1
    assert object_versions(s3, PUBLIC, HISTORY_KEY) == 1
    assert object_versions(s3, PRIVATE, cams_key(TARGET)) == 0
    assert len(_ledger(s3)) == 1
    assert any("CAMS save failed (ConnectionError)" in r.getMessage() for r in caplog.records)
    assert not any("Open-Meteo unreachable" in r.getMessage() for r in caplog.records)


def test_a_failed_score_still_saves_cams(s3: Any) -> None:
    _job(s3, publish=True)
    with pytest.raises(ScoringError):
        _later_job(s3, publish=True, fail={SCORED_DAY})
    assert object_versions(s3, PRIVATE, cams_key(date(2026, 11, 24))) == 1


def test_a_failed_forecast_saves_no_cams(s3: Any) -> None:
    empty = fetcher(observed_day({SITES[0]: 10, SITES[1]: 10}))
    cams = CamsFetcher()
    with pytest.raises(NoForecastError):
        _job(s3, publish=True, fetch=empty, cams=cams)
    assert cams.calls == []


def test_a_retry_saves_cams_once_and_fetches_nothing(s3: Any) -> None:
    _job(s3, publish=True)
    cams = CamsFetcher(value=99.0)
    again = _job(s3, publish=True, cams=cams)
    assert again.cams is not None
    assert again.cams.status == "already_saved"
    assert cams.calls == []
    assert object_versions(s3, PRIVATE, cams_key(TARGET)) == 1


LEAKY = "cell 123.456 at s3://private-bucket/raw/key"


def _leaky_fetch(_: date) -> Any:
    raise ValueError(LEAKY)


def _printed(exc: BaseException) -> str:
    return "".join(traceback.format_exception(exc))


def test_a_foreign_error_is_reported_by_type_only(
    s3: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """#86: the scheduled path, like the CLI's (#56), never carries a foreign message."""
    with caplog.at_level(logging.DEBUG), pytest.raises(JobFailedError) as caught:
        _job(s3, publish=True, fetch=_leaky_fetch)
    assert str(caught.value) == f"{TARGET}: daily job failed: ValueError"
    assert caught.value.__suppress_context__
    assert LEAKY not in _printed(caught.value)
    assert not any(LEAKY in r.getMessage() for r in caplog.records)
    assert len(_ledger(s3)) == 1, "the minutes are still filed"


def test_our_own_errors_keep_their_type_and_message(s3: Any) -> None:
    empty = fetcher(observed_day({SITES[0]: 10, SITES[1]: 10}))
    with pytest.raises(NoForecastError, match=str(TARGET)):
        _job(s3, publish=True, fetch=empty)


def test_a_failure_before_the_target_day_is_known_names_no_day(s3: Any) -> None:
    def broken_clock() -> datetime:
        raise OSError(LEAKY)

    with pytest.raises(JobFailedError) as caught:
        daily_job(
            Settings(_env_file=None, data_bucket=PRIVATE, public_bucket=PUBLIC),
            run_id=RUN,
            scheduled_start=ISSUE_AT,
            publish=False,
            s3=s3,
            fetch_day=fetcher(observed_day()),
            fetch_cams=CamsFetcher(),
            fetch_history=HistoryFetcher(),
            fetch_weather=GfsFetcher(),
            now=broken_clock,
            sites=SITES,
        )
    assert str(caught.value) == "daily job failed: OSError"
    assert LEAKY not in _printed(caught.value)


def test_an_interrupt_is_never_rewrapped(s3: Any) -> None:
    def interrupted(_: date) -> Any:
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        _job(s3, publish=True, fetch=interrupted)


def test_a_failed_score_is_logged_and_raised_by_type_only(
    s3: Any, caplog: pytest.LogCaptureFixture
) -> None:
    _job(s3, publish=True)
    with caplog.at_level(logging.DEBUG), pytest.raises(ScoringError) as caught:
        _later_job(s3, publish=True, fail={SCORED_DAY})
    assert str(caught.value) == f"couldn't score {SCORED_DAY} (ConnectionError)"
    assert any(
        r.getMessage() == f"{SCORED_DAY}: scoring failed (ConnectionError)" for r in caplog.records
    )
    assert not any("AirNow unreachable" in r.getMessage() for r in caplog.records)
    assert not any(r.exc_info for r in caplog.records), "no traceback quotes the message"


def test_a_scheduled_run_keeps_the_days_feature_rows_before_its_forecast(s3: Any) -> None:
    history, gfs = HistoryFetcher(), GfsFetcher()
    outcome = _job(s3, publish=True, history=history, gfs=gfs)
    assert outcome.rows is not None
    assert outcome.rows.status == "kept"
    assert len(history.days) == 7
    assert sorted(gfs.calls) == [(site, TARGET) for site in SITES]
    assert object_versions(s3, PRIVATE, rows_key(TARGET)) == 1
    assert S3Store(s3, PUBLIC).get(rows_key(TARGET)) is None


def test_a_dry_run_keeps_no_feature_rows(s3: Any) -> None:
    outcome = _job(s3, publish=False)
    assert outcome.rows is not None
    assert outcome.rows.status == "dry_run"
    assert object_versions(s3, PRIVATE, rows_key(TARGET)) == 0


def test_a_rows_failure_fails_the_run_but_never_its_forecast_scores_or_cams(
    s3: Any, caplog: pytest.LogCaptureFixture
) -> None:
    with (
        caplog.at_level(logging.ERROR, logger="airwatch"),
        pytest.raises(JobFailedError, match="daily job failed: ConnectionError"),
    ):
        _job(s3, publish=True, gfs=GfsFetcher(fail=True))
    assert object_versions(s3, PRIVATE, record_key(TARGET)) == 1
    assert object_versions(s3, PUBLIC, LATEST_KEY) == 1
    assert object_versions(s3, PRIVATE, cams_key(TARGET)) == 1
    assert object_versions(s3, PRIVATE, rows_key(TARGET)) == 0
    assert len(_ledger(s3)) == 1
    assert any("feature rows failed (ConnectionError)" in r.getMessage() for r in caplog.records)
    assert not any("Open-Meteo unreachable" in r.getMessage() for r in caplog.records)


def test_a_retry_keeps_the_rows_once_and_fetches_nothing(s3: Any) -> None:
    _job(s3, publish=True)
    history, gfs = HistoryFetcher(), GfsFetcher()
    outcome = _job(s3, publish=True, history=history, gfs=gfs)
    assert outcome.rows is not None
    assert outcome.rows.status == "already_kept"
    assert (history.days, gfs.calls) == ([], [])
    assert object_versions(s3, PRIVATE, rows_key(TARGET)) == 1


def test_the_rows_are_built_before_the_forecast_fetches(s3: Any) -> None:
    """D-083: the rows step comes first, so #212's model can read them."""
    order: list[str] = []
    forecast_fetch = fetcher(observed_day())
    history = HistoryFetcher()

    def logged_forecast(day: date) -> Any:
        order.append("forecast")
        return forecast_fetch(day)

    def logged_history(day: date) -> Any:
        order.append("rows")
        return history(day)

    _job(s3, publish=True, fetch=logged_forecast, history=logged_history)
    assert order.index("forecast") > max(i for i, step in enumerate(order) if step == "rows")


@pytest.mark.parametrize("zone", [None, "Pacific/Kiritimati"])
def test_the_kept_rows_are_the_days_rows_in_the_city_zone(s3: Any, zone: str | None) -> None:
    """The rows the job keeps equal `daily_rows` built from the same fetches, in Phoenix time.

    A dropped zone falls back to the process's own; this PC's is an hour from Phoenix, so the
    second case moves it 21 hours away (#88), where a dropped zone moves every day window.
    """
    history, gfs = HistoryFetcher(), GfsFetcher()
    with process_zone(zone) if zone else nullcontext():
        outcome = _job(s3, publish=True, history=history, gfs=gfs)
    pm = concat_hourly(HistoryFetcher()(d)[0] for d in history.days)
    weather = pd.concat([GfsFetcher()(site, TARGET) for site in SITES], ignore_index=True)
    expected = daily_rows(pm, weather, TARGET, sites=SITES, tz=PHOENIX, backfilled=False)
    assert expected["pm_mean_d1"].notna().all()
    assert outcome.rows is not None
    pd.testing.assert_frame_equal(outcome.rows.rows, expected)
    pd.testing.assert_frame_equal(
        decode_rows(S3Store(s3, PRIVATE).get(rows_key(TARGET)) or b""), expected
    )


def test_without_its_own_fetch_the_rows_step_reads_the_forecasts_airnow(s3: Any) -> None:
    airnow = HistoryFetcher()
    outcome = daily_job(
        Settings(_env_file=None, data_bucket=PRIVATE, public_bucket=PUBLIC),
        run_id=RUN,
        scheduled_start=ISSUE_AT,
        publish=True,
        s3=s3,
        fetch_day=airnow,
        fetch_cams=CamsFetcher(),
        fetch_weather=GfsFetcher(),
        now=lambda: NOW,
        sites=SITES,
    )
    assert outcome.rows is not None
    assert outcome.rows.status == "kept"
    issue_day = TARGET - timedelta(days=1)
    assert airnow.days[:7] == [issue_day - timedelta(days=k) for k in range(7, 0, -1)]


def _messages(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records]


def test_each_step_logs_its_day_and_status(s3: Any, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="airwatch"):
        outcome = _job(s3, publish=True)
    usage = outcome.usage
    assert {
        f"{TARGET}: feature rows kept",
        f"{TARGET}: CAMS saved",
        f"{TARGET}: {outcome.run.status}",
        f"compute: this run about {usage.minutes} min; this month {usage.month_total} of "
        f"{MONTHLY_FREE_MIN} free min (alert line {MONTHLY_ALERT_MIN})",
    } <= set(_messages(caplog))


def test_a_month_over_the_alert_line_logs_the_whole_line(
    s3: Any, caplog: pytest.LogCaptureFixture
) -> None:
    earlier = "11111111-2222-4333-8444-555555555555"
    record_run(
        S3Store(s3, PRIVATE), earlier, ISSUE_AT, ISSUE_AT + timedelta(minutes=MONTHLY_ALERT_MIN)
    )
    with caplog.at_level(logging.INFO, logger="airwatch"):
        usage = _job(s3, publish=False).usage
    assert (
        f"compute: this run about {usage.minutes} min; this month {usage.month_total} of "
        f"{MONTHLY_FREE_MIN} free min (alert line {MONTHLY_ALERT_MIN}): OVER THE ALERT LINE"
    ) in _messages(caplog)


def test_failed_steps_log_their_day_and_the_errors_type(
    s3: Any, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.ERROR, logger="airwatch"), pytest.raises(JobFailedError):
        _job(s3, publish=True, gfs=GfsFetcher(fail=True), cams=CamsFetcher(fail=True))
    assert {
        f"{TARGET}: feature rows failed (ConnectionError)",
        f"{TARGET}: CAMS save failed (ConnectionError)",
    } <= set(_messages(caplog))


def _infra_private_prefixes() -> list[str]:
    main_tf = (Path(__file__).parents[2] / "infra" / "main.tf").read_text(encoding="utf-8")
    found = re.search(r"private_prefixes\s*=\s*\[([^\]]*)\]", main_tf)
    assert found, "private_prefixes not found in infra/main.tf"
    return re.findall(r'"([^"]+)"', found.group(1))


def test_every_key_the_job_writes_is_one_its_role_may_write(s3: Any) -> None:
    """moto enforces no IAM, so a key outside the role's prefixes passes here and fails live.

    The Prefect role writes the private bucket only under `infra/main.tf`'s `private_prefixes`
    and the public one only as `*.json` (`infra/iam.tf`); this lists what a scheduled run and
    its T+2 successor really wrote.
    """
    _job(s3, publish=True)
    _later_job(s3, publish=True)
    prefixes = _infra_private_prefixes()
    private = [o["Key"] for o in s3.list_objects_v2(Bucket=PRIVATE).get("Contents", [])]
    public = [o["Key"] for o in s3.list_objects_v2(Bucket=PUBLIC).get("Contents", [])]
    assert private
    assert public
    assert [k for k in private if not k.startswith(tuple(prefixes))] == []
    assert [k for k in public if not k.endswith(".json")] == []


MODEL_FILE = b"a promoted model file"


def _promote(s3: Any) -> None:
    sha = hashlib.sha256(MODEL_FILE).hexdigest()
    key = f"models/promoted/{sha}.bin"
    private = S3Store(s3, PRIVATE)
    private.put(key, MODEL_FILE)
    body = {
        "version": 1,
        "model_key": key,
        "sha256": sha,
        "features_version": FEATURES_VERSION,
        "method": "tcn",
        "mlflow_run_id": "run",
        "promoted_at_utc": "2026-12-08T18:00:00Z",
    }
    private.put(POINTER_KEY, json.dumps(body).encode())


def _stored_record(s3: Any) -> Any:
    return json.loads(S3Store(s3, PRIVATE).get(record_key(TARGET)) or b"null")


def test_a_promoted_model_forecasts_from_the_rows_kept_this_morning(s3: Any) -> None:
    """D-084: the model reads the rows the job built; persistence is kept beside it."""
    _promote(s3)
    outcome = _job(s3, publish=True)
    record = _stored_record(s3)
    assert outcome.run.fallback is None
    assert record["method"] == "tcn"
    assert [f["site_id"] for f in record["forecasts"]] == sorted(SITES)
    assert {f["padded_days"] for f in record["forecasts"]} == {2}
    assert len(record["persistence"]["forecasts"]) == len(SITES)
    latest = json.loads(S3Store(s3, PUBLIC).get(LATEST_KEY) or b"null")
    assert latest["method"] == "tcn"


def test_a_dry_run_forecasts_with_the_model_from_rows_it_never_kept(s3: Any) -> None:
    _promote(s3)
    outcome = _job(s3, publish=False)
    assert outcome.run.record["method"] == "tcn"
    assert object_versions(s3, PRIVATE, rows_key(TARGET)) == 0
    assert object_versions(s3, PRIVATE, record_key(TARGET)) == 0


def test_a_rows_failure_with_a_model_issues_persistence_then_fails_the_run(s3: Any) -> None:
    """D-084: the page still gets a forecast; the run still fails (the rows' own error)."""
    _promote(s3)
    with pytest.raises(JobFailedError, match="daily job failed: ConnectionError"):
        _job(s3, publish=True, gfs=GfsFetcher(fail=True))
    record = _stored_record(s3)
    assert record["method"] == "persistence"
    assert record["model"]["fallback"] == "no_feature_rows"
    assert object_versions(s3, PUBLIC, LATEST_KEY) == 1
    assert object_versions(s3, PRIVATE, cams_key(TARGET)) == 1
    assert len(_ledger(s3)) == 1


def test_a_failing_model_issues_persistence_then_fails_after_scores_and_cams(
    s3: Any, caplog: pytest.LogCaptureFixture
) -> None:
    _promote(s3)
    with (
        caplog.at_level(logging.ERROR, logger="airwatch"),
        pytest.raises(
            ModelFallbackError,
            match=(
                f"^{TARGET}: the model's forecast fell back to persistence "
                r"\(model_failed: ModelForecastError\)$"
            ),
        ),
    ):
        _job(s3, publish=True, served=FakeServed(bad=True))
    assert _stored_record(s3)["method"] == "persistence"
    assert object_versions(s3, PUBLIC, LATEST_KEY) == 1
    assert object_versions(s3, PRIVATE, cams_key(TARGET)) == 1
    assert object_versions(s3, PRIVATE, rows_key(TARGET)) == 1
    assert len(_ledger(s3)) == 1
    assert f"{TARGET}: model forecast failed (ModelForecastError)" in _messages(caplog)


NOTE_KEY = "reports/flags/scoring/forecast_date=2026-11-24/note.json"


def test_a_failed_score_writes_one_note_for_the_watchdog(s3: Any) -> None:
    """#233: D-042's email for a failed scoring is a note the watchdog relays (D-087)."""
    _job(s3, publish=True)
    for _ in range(2):
        with pytest.raises(ScoringError, match="2026-11-21"):
            _later_job(s3, publish=True, fail={SCORED_DAY})
    note = json.loads(S3Store(s3, PRIVATE).get(NOTE_KEY) or b"")
    assert note["failed"] == [{"day": "2026-11-21", "error": "ConnectionError"}]
    assert object_versions(s3, PRIVATE, NOTE_KEY) == 1
    assert object_versions(s3, PRIVATE, cams_key(date(2026, 11, 24))) == 1
    assert object_versions(s3, PRIVATE, record_key(date(2026, 11, 24))) == 1


def test_a_dry_run_with_a_failed_score_writes_no_note(s3: Any) -> None:
    _job(s3, publish=True)
    with pytest.raises(ScoringError):
        _later_job(s3, publish=False, fail={SCORED_DAY})
    assert object_versions(s3, PRIVATE, NOTE_KEY) == 0


def test_a_scored_run_judges_the_rule_and_writes_no_note(
    s3: Any, caplog: pytest.LogCaptureFixture
) -> None:
    _job(s3, publish=True)
    with caplog.at_level(logging.INFO, logger="airwatch"):
        outcome = _later_job(s3, publish=True)
    assert (
        "2026-11-24: retrain rule judged through 2026-11-21, 0 flag(s), 0 file(s) written"
        in _messages(caplog)
    )
    assert outcome.flags is not None
    assert outcome.flags.settled_through == SCORED_DAY
    assert (outcome.flags.retrain, outcome.flags.note, outcome.flags.written) == ((), None, ())


def _failing_flags(*_: Any, **__: Any) -> Any:
    raise ConnectionError("S3 unreachable at s3://private/reports/flags")


def test_a_flags_failure_fails_the_run_last_never_its_forecast_scores_or_cams(
    s3: Any, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _job(s3, publish=True)
    monkeypatch.setattr(monitoring_flags, "check", _failing_flags)
    with (
        caplog.at_level(logging.ERROR, logger="airwatch"),
        pytest.raises(JobFailedError, match="daily job failed: ConnectionError"),
    ):
        _later_job(s3, publish=True)
    assert object_versions(s3, PRIVATE, score_key(SCORED_DAY)) == 1
    assert object_versions(s3, PRIVATE, cams_key(date(2026, 11, 24))) == 1
    history = json.loads(S3Store(s3, PUBLIC).get(HISTORY_KEY) or b"")
    assert any("score" in d for d in history["days"])
    assert len(_ledger(s3)) == 2
    assert "2026-11-24: flags failed (ConnectionError)" in _messages(caplog)
    assert not any("s3://" in r.getMessage() for r in caplog.records)


def test_a_failed_score_and_a_flags_failure_raise_the_scoring_error(
    s3: Any, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _job(s3, publish=True)
    monkeypatch.setattr(monitoring_flags, "check", _failing_flags)
    with caplog.at_level(logging.ERROR, logger="airwatch"), pytest.raises(ScoringError):
        _later_job(s3, publish=True, fail={SCORED_DAY})
    assert "2026-11-24: flags failed (ConnectionError)" in _messages(caplog)
    assert len(_ledger(s3)) == 2


def test_the_note_is_a_key_the_role_may_write(s3: Any) -> None:
    _job(s3, publish=True)
    with pytest.raises(ScoringError):
        _later_job(s3, publish=True, fail={SCORED_DAY})
    assert NOTE_KEY.startswith(tuple(_infra_private_prefixes()))
    assert object_versions(s3, PRIVATE, NOTE_KEY) == 1

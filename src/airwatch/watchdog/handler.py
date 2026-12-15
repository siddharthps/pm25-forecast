"""The watchdog Lambda: the backup trigger for the daily forecast (#16, T9; D-011, D-041).

EventBridge Scheduler calls it twice a day, after the 06:00 Chicago issue time (D-019):

- **08:00, `retry`:** if the target day's record is missing, start the Prefect deployment through
  the Prefect API, publishing, with an idempotency key so a repeated call starts one run, then
  email that the scheduled run was missed. Then add up the month's compute ledger and email once
  a month, the first time it passes the alert line.
- **09:00, `verify`:** if the record is still missing, email. Nothing is started.
- **Mondays (#113, D-058), the weekly lock run:** at 08:00, a create-once marker in S3, then
  GitHub's workflow dispatch of `uv-lock-upgrade.yml` on `main`, then the run's ID recorded; at
  09:00, that run is read back and anything but a success emails. "Monday" is Chicago's date of
  the scheduled time. The forecast checks and the lock checks run independently: a failure in
  one is emailed and raised after the other has run.
- **Mondays at 09:00 (#235, D-089):** if the 07:00 weekly drift run left no summary, email.
  Nothing is started.
- **The flag relay, at both checks (#235, D-089):** every flag file under `reports/flags/` not
  yet relayed is checked field by field, then emailed; a drift or retrain flag also opens a
  GitHub issue (an Issues-only token from SSM). Each step writes a create-once attempt marker
  under `reports/flag-relay/` first, then acts, then a done marker: a flag is sent at most once.
  A refused email is sent again at the next check; an email whose outcome is unknown never is.
  An issue is looked up on GitHub before any retry. A flag under `reports/flags/drill/` says
  DRILL and keeps its own markers.
- **A drill** (`"drill": true`, the owner's test invoke): its own idempotency key, so it
  never uses up a real day's, and DRILL in every email. A drill retry must target a day
  whose issue time hasn't come, so the run it starts refuses as too early and can't publish.

"Done" is the S3 record (D-011), never Prefect's run state. Any error emails its type and is
re-raised, so the Lambda's error alarm fires too: the watchdog fails closed. The Prefect key and
the GitHub tokens are read from SSM at call time and never logged or emailed.

The zip ships this file alone as `handler.py`, with boto3 and tzdata from
`requirements/watchdog.txt` (`airwatch.watchdog.build`). So it imports only the standard library
and boto3. Its record key, ledger rules and target day are tested against the forecast's own.
"""

import contextlib
import json
import logging
import os
import re
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import boto3
from botocore.exceptions import ClientError

__all__ = [
    "ALERT_MINUTES",
    "ALERT_PREFIX",
    "DRIFT_PREFIX",
    "FLAGS_PREFIX",
    "FREE_MINUTES",
    "ISSUE_PAGE",
    "LEDGER_PREFIX",
    "LOCK_PREFIX",
    "MAX_ISSUE_PAGES",
    "RELAY_PREFIX",
    "Clients",
    "Config",
    "WatchdogError",
    "configure_logging",
    "drift_summary_key",
    "handle",
    "lambda_handler",
    "lock_day",
    "record_key",
    "target_day",
]

ISSUE_TZ = ZoneInfo("America/Chicago")
ISSUE_TIME = time(6)
LEDGER_PREFIX = "reports/compute/"
ALERT_PREFIX = "reports/compute-alerts/"
LOCK_PREFIX = "reports/lock-runs/"
LOCK_WEEKDAY = 0
LOCK_REF = "main"
GITHUB_API = "https://api.github.com"
GITHUB_API_VERSION = "2026-03-10"
HTTP_OK = 200
ALERT_MINUTES = 300
FREE_MINUTES = 500
HTTP_TIMEOUT_S = 20
HTTP_CREATED = 201
HTTP_EXISTING = 200
SUBJECT = "[pm25-forecast]"
SDK_LOGGERS = ("boto3", "botocore", "s3transfer", "urllib3")
MAX_SHOWN = 60
FLAGS_PREFIX = "reports/flags/"
RELAY_PREFIX = "reports/flag-relay/"
DRIFT_PREFIX = "reports/drift/"
DRILL_DIR = "drill/"
ISSUE_PAGE = 100
MAX_ISSUE_PAGES = 10
LOOKUP_SLACK = timedelta(minutes=5)
HTTP_CLIENT_ERRORS = range(400, 500)
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
RULE = re.compile(r"D-[0-9]{3}")
DATE = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"

log = logging.getLogger(__name__)

Post = Callable[[str, bytes, Mapping[str, str]], tuple[int, bytes]]
Get = Callable[[str, Mapping[str, str]], tuple[int, bytes]]
Check = Callable[[], dict[str, Any]]


class WatchdogError(RuntimeError):
    """A problem the watchdog found itself. Raised after its email, so the error alarm fires too."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.emailed = False


@dataclass(frozen=True)
class Config:
    data_bucket: str
    topic_arn: str
    prefect_key_parameter: str
    prefect_api_url: str
    deployment_id: str
    github_token_parameter: str
    github_repo: str
    lock_workflow: str
    issues_token_parameter: str

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Config":
        """Read the Lambda's environment; a missing setting raises KeyError."""
        api = env["PREFECT_API_URL"].rstrip("/")
        if not api.startswith("https://"):
            raise ValueError("PREFECT_API_URL must be https")
        return cls(
            data_bucket=env["DATA_BUCKET"],
            topic_arn=env["ALERT_TOPIC_ARN"],
            prefect_key_parameter=env["PREFECT_KEY_PARAMETER"],
            prefect_api_url=api,
            deployment_id=env["PREFECT_DEPLOYMENT_ID"],
            github_token_parameter=env["GITHUB_TOKEN_PARAMETER"],
            github_repo=env["GITHUB_REPO"],
            lock_workflow=env["LOCK_WORKFLOW"],
            issues_token_parameter=env["GITHUB_ISSUES_TOKEN_PARAMETER"],
        )


@dataclass(frozen=True)
class Clients:
    """The outside world: boto3 clients (or moto's), and HTTPS POST and GET (or fakes)."""

    s3: Any
    ssm: Any
    sns: Any
    post: Post
    get: Get


def target_day(at: datetime) -> date:
    """The day forecast by the latest issue at or before `at`: Chicago's date of `at`, plus one."""
    local = at.astimezone(ISSUE_TZ)
    if local.time() < ISSUE_TIME:
        raise WatchdogError(f"{at.isoformat()} is before the 06:00 Chicago issue time")
    return local.date() + timedelta(days=1)


def lock_day(at: datetime) -> date | None:
    """Chicago's date of `at` if it's a Monday (the weekly lock run's day), else None."""
    local = at.astimezone(ISSUE_TZ)
    return local.date() if local.weekday() == LOCK_WEEKDAY else None


def record_key(day: date) -> str:
    """The forecast's record for `day` (D-034; tested equal to airwatch.forecast.record)."""
    return f"records/forecast_date={day.isoformat()}/forecast.json"


def _scheduled_time(event: Mapping[str, Any]) -> datetime:
    raw = event.get("scheduled_time")
    got = repr(raw)[:MAX_SHOWN]
    if not isinstance(raw, str) or not raw.endswith("Z"):
        raise WatchdogError(
            f"the event needs scheduled_time as UTC, e.g. 2026-11-21T14:00:00Z; got {got}"
        )
    try:
        return datetime.fromisoformat(raw).astimezone(UTC)
    except ValueError as exc:
        raise WatchdogError(f"scheduled_time isn't an ISO time; got {got}") from exc


def _exists(s3: Any, bucket: str, key: str) -> bool:
    found = s3.list_objects_v2(Bucket=bucket, Prefix=key, MaxKeys=1).get("Contents", [])
    return any(o["Key"] == key for o in found)


def _month_minutes(s3: Any, bucket: str, at: datetime) -> int:
    prefix = f"{LEDGER_PREFIX}month={at:%Y-%m}/"
    total = 0
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            body = s3.get_object(Bucket=bucket, Key=obj["Key"])["Body"].read()
            total += int(json.loads(body)["minutes"])
    return total


def _created_once(s3: Any, bucket: str, key: str, body: bytes) -> bool:
    """Create `key` only if absent (S3 conditional write, D-034); False if it already exists."""
    try:
        s3.put_object(Bucket=bucket, Key=key, Body=body, IfNoneMatch="*")
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in {"PreconditionFailed", "412"}:
            return False
        raise
    return True


def _email(sns: Any, topic: str, subject: str, message: str, *, drill: bool = False) -> None:
    label = f"{SUBJECT} DRILL" if drill else SUBJECT
    sns.publish(TopicArn=topic, Subject=f"{label} {subject}"[:100], Message=message)


def _start_run(config: Config, ssm: Any, post: Post, day: date, *, drill: bool) -> tuple[str, str]:
    """Start one publishing run for `day`; returns ("started" | "already started", run name)."""
    try:
        key = ssm.get_parameter(Name=config.prefect_key_parameter, WithDecryption=True)
        token = key["Parameter"]["Value"]
    except Exception as exc:
        raise WatchdogError(f"couldn't read the Prefect key: {_kind(exc)}") from None
    body = {
        "parameters": {"publish": True, "target_day": day.isoformat()},
        "idempotency_key": f"watchdog-{'drill-' if drill else ''}{day.isoformat()}",
        "tags": ["watchdog", "drill"] if drill else ["watchdog"],
    }
    url = f"{config.prefect_api_url}/deployments/{config.deployment_id}/create_flow_run"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    try:
        status, reply = post(url, json.dumps(body).encode("utf-8"), headers)
    except Exception as exc:
        raise WatchdogError(f"Prefect didn't answer: {type(exc).__name__}") from None
    if status not in {HTTP_CREATED, HTTP_EXISTING}:
        raise WatchdogError(f"Prefect refused the run: HTTP {status}")
    name = str(json.loads(reply).get("name", "?"))
    return ("already started" if status == HTTP_EXISTING else "started"), name


def _kind(exc: Exception) -> str:
    """An error's kind without its text (which can hold URLs or values): AWS code, else type."""
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        code = response.get("Error", {}).get("Code")
        if code:
            return str(code)
    return type(exc).__name__


def _retry(config: Config, aws: Clients, at: datetime, *, drill: bool) -> dict[str, Any]:
    day = target_day(at)
    result: dict[str, Any] = {"mode": "retry", "target_day": day.isoformat()}
    if _exists(aws.s3, config.data_bucket, record_key(day)):
        result["record"] = "present"
    else:
        result["record"] = "missing"
        try:
            outcome, name = _start_run(config, aws.ssm, aws.post, day, drill=drill)
        except WatchdogError as exc:
            _email(
                aws.sns,
                config.topic_arn,
                f"forecast for {day} missing, retry FAILED",
                f"No record for {day} at 08:00 Chicago, and the watchdog couldn't start a "
                f"retry: {exc}. Check Prefect Cloud and the forecast logs.",
                drill=drill,
            )
            exc.emailed = True
            raise
        result["retry"] = outcome
        _email(
            aws.sns,
            config.topic_arn,
            f"forecast for {day} missed, retry {outcome}",
            f"No record for {day} at 08:00 Chicago: the 06:00 run didn't finish. The watchdog's "
            f"retry run is {outcome} ({name}). The 09:00 check emails if it's still missing.",
            drill=drill,
        )
    result["month_minutes"] = _minutes_check(config, aws, at)
    return result


def _minutes_check(config: Config, aws: Clients, at: datetime) -> int:
    total = _month_minutes(aws.s3, config.data_bucket, at)
    if total > ALERT_MINUTES:
        marker = f"{ALERT_PREFIX}month={at:%Y-%m}/over-{ALERT_MINUTES}.json"
        note = {"month_minutes": total, "noted_utc": at.isoformat()}
        if _created_once(aws.s3, config.data_bucket, marker, json.dumps(note).encode("utf-8")):
            _email(
                aws.sns,
                config.topic_arn,
                f"Prefect minutes over {ALERT_MINUTES}",
                f"This month's Prefect managed runs total about {total} of the free "
                f"{FREE_MINUTES} minutes (alert line {ALERT_MINUTES}). Ledger: "
                f"{LEDGER_PREFIX}month={at:%Y-%m}/. This email is sent once a month.",
            )
    return total


def _verify(config: Config, aws: Clients, at: datetime, *, drill: bool) -> dict[str, Any]:
    day = target_day(at)
    present = _exists(aws.s3, config.data_bucket, record_key(day))
    if not present:
        _email(
            aws.sns,
            config.topic_arn,
            f"forecast for {day} still missing",
            f"No record for {day} at 09:00 Chicago, after the 08:00 retry. The page still "
            "shows the previous forecast. Check Prefect Cloud and the forecast logs.",
            drill=drill,
        )
    record = "present" if present else "missing"
    return {"mode": "verify", "target_day": day.isoformat(), "record": record}


def _lock_keys(day: date, *, drill: bool) -> tuple[str, str]:
    """The week's create-once dispatch marker and its recorded run (a drill keeps its own)."""
    suffix = "-drill" if drill else ""
    base = f"{LOCK_PREFIX}date={day.isoformat()}/"
    return f"{base}dispatch{suffix}.json", f"{base}run{suffix}.json"


def _github_headers(ssm: Any, parameter: str, name: str = "GitHub token") -> dict[str, str]:
    try:
        reply = ssm.get_parameter(Name=parameter, WithDecryption=True)
        token = reply["Parameter"]["Value"]
    except Exception as exc:
        raise WatchdogError(f"couldn't read the {name}: {_kind(exc)}") from None
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": GITHUB_API_VERSION,
        "Content-Type": "application/json",
    }


def _dispatched_run_id(config: Config, aws: Clients) -> int:
    headers = _github_headers(aws.ssm, config.github_token_parameter)
    url = (
        f"{GITHUB_API}/repos/{config.github_repo}/actions/workflows/"
        f"{config.lock_workflow}/dispatches"
    )
    try:
        status, reply = aws.post(url, json.dumps({"ref": LOCK_REF}).encode("utf-8"), headers)
    except Exception as exc:
        raise WatchdogError(f"GitHub didn't answer: {type(exc).__name__}") from None
    if status != HTTP_OK:
        raise WatchdogError(f"GitHub refused the lock run: HTTP {status}")
    try:
        return int(json.loads(reply)["workflow_run_id"])
    except (KeyError, TypeError, ValueError):
        raise WatchdogError("GitHub's reply named no run ID") from None


def _lock_dispatch(config: Config, aws: Clients, at: datetime, *, drill: bool) -> dict[str, Any]:
    """Monday 08:00: start the weekly lock run once (marker first), and record its run ID."""
    day = lock_day(at)
    if day is None:
        return {"lock": "not due"}
    marker, run_key = _lock_keys(day, drill=drill)
    note = json.dumps({"dispatched_utc": at.isoformat()}).encode("utf-8")
    if not _created_once(aws.s3, config.data_bucket, marker, note):
        return {"lock": "already dispatched"}
    try:
        run_id = _dispatched_run_id(config, aws)
    except WatchdogError as exc:
        _email(
            aws.sns,
            config.topic_arn,
            f"weekly lock run NOT started ({day})",
            f"Monday {day}, 08:00 Chicago: the watchdog couldn't start the weekly uv lock run: "
            f"{exc}. Start it by hand: gh workflow run {config.lock_workflow} --ref {LOCK_REF}.",
            drill=drill,
        )
        exc.emailed = True
        raise
    body = json.dumps({"run_id": run_id, "dispatched_utc": at.isoformat()}).encode("utf-8")
    aws.s3.put_object(Bucket=config.data_bucket, Key=run_key, Body=body)
    return {"lock": "dispatched", "lock_run_id": run_id}


def _lock_verify(config: Config, aws: Clients, at: datetime, *, drill: bool) -> dict[str, Any]:
    """Monday 09:00: email unless the recorded lock run finished with success."""
    day = lock_day(at)
    if day is None:
        return {"lock": "not due"}
    _, run_key = _lock_keys(day, drill=drill)
    if not _exists(aws.s3, config.data_bucket, run_key):
        _email(
            aws.sns,
            config.topic_arn,
            f"weekly lock run missing ({day})",
            f"No weekly uv lock run was recorded for Monday {day} by 09:00 Chicago. Start it by "
            f"hand: gh workflow run {config.lock_workflow} --ref {LOCK_REF}.",
            drill=drill,
        )
        return {"lock": "missing"}
    stored = aws.s3.get_object(Bucket=config.data_bucket, Key=run_key)["Body"].read()
    run_id = int(json.loads(stored)["run_id"])
    headers = _github_headers(aws.ssm, config.github_token_parameter)
    url = f"{GITHUB_API}/repos/{config.github_repo}/actions/runs/{run_id}"
    try:
        status, reply = aws.get(url, headers)
    except Exception as exc:
        raise WatchdogError(f"GitHub didn't answer: {type(exc).__name__}") from None
    if status != HTTP_OK:
        raise WatchdogError(f"GitHub didn't return lock run {run_id}: HTTP {status}")
    run = json.loads(reply)
    if not str(run.get("path", "")).startswith(f".github/workflows/{config.lock_workflow}"):
        raise WatchdogError(f"run {run_id} isn't the lock workflow")
    if run.get("status") == "completed" and run.get("conclusion") == "success":
        return {"lock": "succeeded", "lock_run_id": run_id}
    shown = str(run.get("conclusion") or run.get("status") or "unknown")
    _email(
        aws.sns,
        config.topic_arn,
        f"weekly lock run {shown} ({day})",
        f"The weekly uv lock run for Monday {day} hadn't succeeded by 09:00 Chicago "
        f"(state: {shown}): "
        f"{run.get('html_url', run_id)}",
        drill=drill,
    )
    return {"lock": shown, "lock_run_id": run_id}


def drift_summary_key(day: date) -> str:
    """The weekly drift run's durable record (D-088; tested equal to airwatch.monitoring.weekly)."""
    return f"{DRIFT_PREFIX}week={day.isoformat()}/summary.json"


def _drift_verify(config: Config, aws: Clients, at: datetime, *, drill: bool) -> dict[str, Any]:
    """Monday 09:00: email if the 07:00 weekly drift run left no summary. Nothing is started."""
    day = lock_day(at)
    if day is None:
        return {"drift": "not due"}
    if _exists(aws.s3, config.data_bucket, drift_summary_key(day)):
        return {"drift": "present"}
    _email(
        aws.sns,
        config.topic_arn,
        f"weekly drift check missing ({day})",
        f"No weekly drift summary for Monday {day} by 09:00 Chicago: the 07:00 weekly-drift run "
        "didn't finish. Check its runs in Prefect Cloud. The watchdog starts nothing for it.",
        drill=drill,
    )
    return {"drift": "missing"}


@dataclass(frozen=True)
class Flag:
    """A flag file, checked field by field, and what the email and the issue say about it."""

    key: str
    drill: bool
    opens_issue: bool
    title: str
    text: str

    @property
    def name(self) -> str:
        return self.key.removeprefix(FLAGS_PREFIX)

    @property
    def base(self) -> str:
        return _base(self.name)


FLAG_FILES = {
    "retrain": ("retrain/day=", "flag.json", True),
    "drift": ("drift/week=", "flag.json", True),
    "scoring_failed": ("scoring/forecast_date=", "note.json", False),
}
FLAG_FIELDS = {
    "retrain": {"kind", "day", "streak_start", "streak_days", "rule", "written_at_utc"},
    "drift": {"kind", "run_day", "columns", "count", "rule", "written_at_utc"},
    "scoring_failed": {"kind", "forecast_date", "failed", "written_at_utc"},
}
STEPS = ("email", "issue")


def _base(name: str) -> str:
    """Where a flag's relay markers live: under its own path, so a drill keeps its own."""
    return f"{RELAY_PREFIX}{name.removesuffix('.json')}/"


def _flag_kind(key: str) -> tuple[str, date, bool]:
    """A flag file's kind, day and drill mark from its key; anything else is refused."""
    rest = key.removeprefix(FLAGS_PREFIX)
    drill = rest.startswith(DRILL_DIR)
    rest = rest.removeprefix(DRILL_DIR)
    for kind, (folder, filename, _) in FLAG_FILES.items():
        found = re.fullmatch(f"{re.escape(folder)}({DATE})/{re.escape(filename)}", rest)
        if found is not None:
            with contextlib.suppress(ValueError):
                return kind, date.fromisoformat(found[1]), drill
    raise WatchdogError(f"{key.removeprefix(FLAGS_PREFIX)}: not a flag file this relay knows")


def _steps(key: str) -> tuple[str, ...]:
    return STEPS if FLAG_FILES[_flag_kind(key)[0]][2] else STEPS[:1]


class _FlagFields:
    """Reads a flag's fields, refusing by field name, never echoing a value (#56)."""

    def __init__(self, name: str, body: Mapping[str, Any]) -> None:
        self.name = name
        self.body = body

    def refuse(self, field_name: str, why: str) -> WatchdogError:
        return WatchdogError(f"{self.name}: {field_name} {why}")

    def day(self, field_name: str) -> date:
        raw = self.body[field_name]
        if isinstance(raw, str) and re.fullmatch(DATE, raw):
            with contextlib.suppress(ValueError):
                return date.fromisoformat(raw)
        raise self.refuse(field_name, "isn't a date")

    def count(self, field_name: str) -> int:
        raw = self.body[field_name]
        if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 1:
            return raw
        raise self.refuse(field_name, "isn't a positive whole number")

    def rule(self) -> str:
        raw = self.body["rule"]
        if isinstance(raw, str) and RULE.fullmatch(raw):
            return raw
        raise self.refuse("rule", "isn't a decision's number")

    def names(self, field_name: str) -> list[str]:
        raw = self.body[field_name]
        if (
            isinstance(raw, list)
            and raw
            and all(isinstance(n, str) and NAME.fullmatch(n) for n in raw)
            and len(set(raw)) == len(raw)
        ):
            return list(raw)
        raise self.refuse(field_name, "isn't a list of distinct names")

    def written(self) -> None:
        raw = self.body["written_at_utc"]
        with contextlib.suppress(TypeError, ValueError):
            if datetime.fromisoformat(raw).utcoffset() == timedelta(0):
                return
        raise self.refuse("written_at_utc", "isn't a UTC time")


def _read_flag(s3: Any, bucket: str, key: str) -> Flag:
    kind, key_day, drill = _flag_kind(key)
    name = key.removeprefix(FLAGS_PREFIX)
    try:
        body = json.loads(s3.get_object(Bucket=bucket, Key=key)["Body"].read())
    except ValueError:
        raise WatchdogError(f"{name}: isn't JSON") from None
    if not isinstance(body, dict) or set(body) != FLAG_FIELDS[kind] or body["kind"] != kind:
        raise WatchdogError(f"{name}: its fields aren't a {kind} file's")
    fields = _FlagFields(name, body)
    fields.written()
    title, text = _describe(kind, fields, key_day)
    return Flag(key=key, drill=drill, opens_issue=FLAG_FILES[kind][2], title=title, text=text)


def _describe(kind: str, fields: _FlagFields, key_day: date) -> tuple[str, str]:
    """The flag's title and text: dates, counts, rule numbers and identifier names only."""
    day_field = {"retrain": "day", "drift": "run_day", "scoring_failed": "forecast_date"}[kind]
    if fields.day(day_field) != key_day:
        raise fields.refuse(day_field, "isn't the day in its key")
    if kind == "retrain":
        start, days, rule = fields.day("streak_start"), fields.count("streak_days"), fields.rule()
        if start >= key_day:
            raise fields.refuse("streak_start", "isn't before the flagged day")
        return (
            f"retrain flag: the model trailed persistence {days} days (to {key_day})",
            f"The retrain rule ({rule}) flagged {key_day}: on {days} compared days in a row, from "
            f"{start}, the model's rolling error was worse than persistence's. Time to retrain.",
        )
    if kind == "drift":
        columns, count, rule = fields.names("columns"), fields.count("count"), fields.rule()
        if count != len(columns):
            raise fields.refuse("count", "isn't the number of columns")
        return (
            f"drift flag: {count} inputs drifted (week of {key_day})",
            f"The weekly drift check ({rule}) for the week ending {key_day} found {count} inputs "
            f"at or over their thresholds: {', '.join(columns)}. Its report is in the private "
            f"bucket under {DRIFT_PREFIX}week={key_day}/.",
        )
    failed = fields.body["failed"]
    if not (
        isinstance(failed, list)
        and failed
        and all(isinstance(f, dict) and set(f) == {"day", "error"} for f in failed)
    ):
        raise fields.refuse("failed", "isn't a list of days and errors")
    lines = []
    for item in failed:
        entry = _FlagFields(fields.name, item)
        error = item["error"]
        if not (isinstance(error, str) and NAME.fullmatch(error)):
            raise fields.refuse("failed", "holds an error that isn't a type name")
        lines.append(f"{entry.day('day')}: {error}")
    plural = "day" if len(lines) == 1 else "days"
    return (
        f"scoring failed for {len(lines)} {plural} (run of {key_day})",
        f"The daily run of {key_day} couldn't score these days (D-087):\n" + "\n".join(lines),
    )


def _list_keys(s3: Any, bucket: str, prefix: str) -> list[str]:
    pages = s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix)
    return sorted(o["Key"] for page in pages for o in page.get("Contents", []))


def _attempts(keys: set[str], base: str, step: str) -> int:
    pattern = re.compile(f"{re.escape(base)}{step}-attempt-([0-9]+)\\.json")
    found = [int(m[1]) for k in keys if (m := pattern.fullmatch(k)) is not None]
    return max(found, default=0)


def _stamp(s3: Any, bucket: str, key: str, data: Mapping[str, Any]) -> None:
    s3.put_object(Bucket=bucket, Key=key, Body=json.dumps(dict(data)).encode("utf-8"))


def _refused(exc: Exception) -> bool:
    """Only an AWS answer of 4xx says the email wasn't accepted; anything else may have sent it."""
    response = getattr(exc, "response", None)
    if not isinstance(response, dict):
        return False
    return response.get("ResponseMetadata", {}).get("HTTPStatusCode") in HTTP_CLIENT_ERRORS


def _relay_email(config: Config, aws: Clients, flag: Flag, keys: set[str], now: datetime) -> str:
    """Email the flag at most once. A refusal is retried at the next check; an unknown outcome
    never is, because SNS can't be asked whether it sent."""
    base, bucket = flag.base, config.data_bucket
    tried = _attempts(keys, base, "email")
    if tried and f"{base}email-refused-{tried}.json" not in keys:
        return "unknown"
    attempt = tried + 1
    stamp = {"at_utc": now.isoformat()}
    if not _created_once(aws.s3, bucket, f"{base}email-attempt-{attempt}.json", _json(stamp)):
        return "claimed"
    message = f"{flag.text}\n\nFlag file (private bucket): {flag.key}"
    if flag.opens_issue:
        message += "\nThe watchdog opens a GitHub issue for it too."
    try:
        _email(aws.sns, config.topic_arn, flag.title, message, drill=flag.drill)
    except Exception as exc:
        if _refused(exc):
            refused = {**stamp, "error": _kind(exc)}
            _stamp(aws.s3, bucket, f"{base}email-refused-{attempt}.json", refused)
            raise WatchdogError(
                f"{flag.name}: its email was refused ({_kind(exc)}); the next check sends it again"
            ) from None
        raise WatchdogError(
            f"{flag.name}: its email may not have gone out ({_kind(exc)}). It isn't sent again: "
            "read the flag file in the private bucket."
        ) from None
    _stamp(aws.s3, bucket, f"{base}email-done.json", stamp)
    return "sent"


def _json(data: Mapping[str, Any]) -> bytes:
    return json.dumps(dict(data)).encode("utf-8")


def _issue_marker(key: str) -> str:
    """The line in the issue's body the lookup finds it by."""
    return f"Flag file (private bucket): `{key}`"


def _find_issue(
    config: Config, get: Get, headers: Mapping[str, str], key: str, since: datetime
) -> int | None:
    """The issue already opened for `key` since `since`, if any (issues and PRs, by last update)."""
    stamp = since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    marker = _issue_marker(key)
    for page in range(1, MAX_ISSUE_PAGES + 1):
        url = (
            f"{GITHUB_API}/repos/{config.github_repo}/issues?state=all&since={stamp}"
            f"&per_page={ISSUE_PAGE}&page={page}"
        )
        try:
            status, reply = get(url, headers)
        except Exception as exc:
            raise WatchdogError(
                f"GitHub didn't answer the issue lookup: {type(exc).__name__}"
            ) from None
        if status != HTTP_OK:
            raise WatchdogError(f"GitHub refused the issue lookup: HTTP {status}")
        items = json.loads(reply)
        for item in items:
            if "pull_request" not in item and marker in str(item.get("body") or ""):
                return int(item["number"])
        if len(items) < ISSUE_PAGE:
            return None
    raise WatchdogError(
        f"more than {ISSUE_PAGE * MAX_ISSUE_PAGES} issues to search since {stamp}; "
        "open the flag's issue by hand"
    )


def _relay_issue(config: Config, aws: Clients, flag: Flag, keys: set[str], now: datetime) -> str:
    """Open the flag's issue at most once: after any failed attempt, look it up before retrying."""
    base, bucket = flag.base, config.data_bucket
    done = f"{base}issue-done.json"
    headers = _github_headers(aws.ssm, config.issues_token_parameter, "GitHub issues token")
    tried = _attempts(keys, base, "issue")
    if tried:
        first = aws.s3.get_object(Bucket=bucket, Key=f"{base}issue-attempt-1.json")["Body"].read()
        since = datetime.fromisoformat(json.loads(first)["at_utc"]) - LOOKUP_SLACK
        number = _find_issue(config, aws.get, headers, flag.key, since)
        if number is not None:
            _stamp(aws.s3, bucket, done, {"number": number, "at_utc": now.isoformat()})
            return "found"
    stamp = {"at_utc": now.isoformat()}
    if not _created_once(aws.s3, bucket, f"{base}issue-attempt-{tried + 1}.json", _json(stamp)):
        return "claimed"
    label = "[DRILL] " if flag.drill else ""
    issue = {
        "title": f"{label}{flag.title[:1].upper()}{flag.title[1:]}",
        "body": f"{flag.text}\n\n{_issue_marker(flag.key)}\n\nOpened by the watchdog's flag "
        "relay (#235). Close it once the flag is handled.",
    }
    url = f"{GITHUB_API}/repos/{config.github_repo}/issues"
    try:
        status, reply = aws.post(url, _json(issue), headers)
    except Exception as exc:
        raise WatchdogError(
            f"{flag.name}: GitHub didn't answer ({type(exc).__name__}); the next check looks for "
            "the issue before opening it"
        ) from None
    if status != HTTP_CREATED:
        raise WatchdogError(
            f"{flag.name}: GitHub refused the issue: HTTP {status}; the next check tries again"
        )
    try:
        number = int(json.loads(reply)["number"])
    except (KeyError, TypeError, ValueError):
        raise WatchdogError(f"{flag.name}: GitHub's reply named no issue number") from None
    _stamp(aws.s3, bucket, done, {"number": number, "at_utc": now.isoformat()})
    return "opened"


def _relay(config: Config, aws: Clients, now: datetime) -> dict[str, Any]:
    """Every flag file not yet relayed: emailed, and a drift or retrain flag's issue opened. Each
    failure is emailed; the others still go; then the log names each flag's outcome and one error
    says how many failed."""
    keys = set(_list_keys(aws.s3, config.data_bucket, RELAY_PREFIX))
    relays = {"email": _relay_email, "issue": _relay_issue}
    outcomes: dict[str, dict[str, str]] = {}
    failed = 0
    for key in _list_keys(aws.s3, config.data_bucket, FLAGS_PREFIX):
        name = key.removeprefix(FLAGS_PREFIX)
        drill = name.startswith(DRILL_DIR)
        try:
            pending = [s for s in _steps(key) if f"{_base(name)}{s}-done.json" not in keys]
            if not pending:
                continue
            flag = _read_flag(aws.s3, config.data_bucket, key)
        except Exception as exc:
            _report(exc, config, aws, drill=drill)
            outcomes[name] = {"file": "refused"}
            failed += 1
            continue
        for step in pending:
            try:
                outcome = relays[step](config, aws, flag, keys, now)
            except Exception as exc:
                _report(exc, config, aws, drill=drill)
                outcome = "failed"
                failed += 1
            outcomes.setdefault(name, {})[step] = outcome
    if failed:
        log.warning("flag relay %s", json.dumps({"flags": outcomes}))
        error = WatchdogError(f"the flag relay failed {failed} step(s), each emailed")
        error.emailed = True
        raise error
    return {"flags": outcomes}


def _drill(event: Mapping[str, Any], mode: object, at: datetime, now: datetime) -> bool:
    """Whether this is a drill; a drill retry may only target a day not yet issued."""
    drill: object = event.get("drill", False)
    if not isinstance(drill, bool):
        raise WatchdogError("drill must be true or false")
    if drill and mode == "retry":
        issue = datetime.combine(target_day(at) - timedelta(days=1), ISSUE_TIME, ISSUE_TZ)
        if issue <= now:
            raise WatchdogError(
                f"a drill retry must target a day not yet issued; {issue.isoformat()} has passed"
            )
    return drill


def handle(
    event: Mapping[str, Any],
    *,
    config: Config,
    aws: Clients,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Run the forecast check, the lock check, on Monday at 09:00 the drift check, then the flag
    relay. Each failure is emailed; the first is re-raised once all have run (fail closed, and no
    check skips another)."""
    drill = event.get("drill") is True
    current = now or datetime.now(UTC)
    try:
        at = _scheduled_time(event)
        mode = event.get("mode")
        drill = _drill(event, mode, at, current)
        checks: tuple[Check, ...]
        if mode == "retry":
            checks = (
                lambda: _retry(config, aws, at, drill=drill),
                lambda: _lock_dispatch(config, aws, at, drill=drill),
                lambda: _relay(config, aws, current),
            )
        elif mode == "verify":
            checks = (
                lambda: _verify(config, aws, at, drill=drill),
                lambda: _lock_verify(config, aws, at, drill=drill),
                lambda: _drift_verify(config, aws, at, drill=drill),
                lambda: _relay(config, aws, current),
            )
        else:
            raise WatchdogError(f"unknown mode {mode!r}: expected 'retry' or 'verify'")
    except Exception as exc:
        _report(exc, config, aws, drill=drill)
        raise
    result: dict[str, Any] = {}
    failures: list[Exception] = []
    for check in checks:
        try:
            result.update(check())
        except Exception as exc:
            _report(exc, config, aws, drill=drill)
            failures.append(exc)
    log.info("watchdog %s", json.dumps(result))
    if failures:
        raise failures[0]
    return result


def _report(exc: Exception, config: Config, aws: Clients, *, drill: bool) -> None:
    """Email a failure not already emailed: our own message, or another error's kind only."""
    if isinstance(exc, WatchdogError):
        if exc.emailed:
            return
        message = f"The watchdog failed: {exc}"
    else:
        message = f"The watchdog failed: {_kind(exc)}. Its CloudWatch logs have the details."
    _email(aws.sns, config.topic_arn, "watchdog error", message, drill=drill)


def configure_logging() -> None:
    """INFO for our lines. The SDK stays at WARNING: at DEBUG, botocore logs response bodies,
    and the SSM reply holds the decrypted key."""
    logging.getLogger().setLevel(logging.INFO)
    for name in SDK_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)


def _urllib_post(  # pragma: no cover  (holds a rule: issue 335)
    url: str, body: bytes, headers: Mapping[str, str]
) -> tuple[int, bytes]:
    request = urllib.request.Request(  # noqa: S310  (Config.from_env allows only https)
        url, data=body, headers=dict(headers), method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_S) as response:  # noqa: S310
            return int(response.status), bytes(response.read())
    except urllib.error.HTTPError as exc:
        return int(exc.code), b"{}"


def _urllib_get(  # pragma: no cover  (holds a rule: issue 335)
    url: str, headers: Mapping[str, str]
) -> tuple[int, bytes]:
    request = urllib.request.Request(url, headers=dict(headers), method="GET")  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_S) as response:  # noqa: S310
            return int(response.status), bytes(response.read())
    except urllib.error.HTTPError as exc:
        return int(exc.code), b"{}"


def lambda_handler(  # pragma: no cover  (pure wiring: the real clients)
    event: dict[str, Any], _context: object
) -> dict[str, Any]:
    """The Lambda entry point: real AWS clients and HTTP, settings from the environment."""
    configure_logging()
    return handle(
        event,
        config=Config.from_env(os.environ),
        aws=Clients(
            s3=boto3.client("s3"),
            ssm=boto3.client("ssm"),
            sns=boto3.client("sns"),
            post=_urllib_post,
            get=_urllib_get,
        ),
    )

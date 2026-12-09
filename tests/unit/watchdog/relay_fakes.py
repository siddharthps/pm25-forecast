"""The flag relay tests' shared fakes, flag files and check runner (#235)."""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

from airwatch.forecast.record import record_key
from airwatch.monitoring import weekly
from airwatch.watchdog import handler as wd
from tests.unit.watchdog.moto_aws import (
    BUCKET,
    GH_PARAM,
    ISSUES_PARAM,
    PARAM,
    Aws,
)

REPO = "siddharthps/pm25-forecast"
API = "https://api.prefect.cloud/api/accounts/a/workspaces/w"
NOW = datetime(2026, 12, 14, 14, 0, 30, tzinfo=UTC)
LATER = NOW + timedelta(hours=1)
RETRY = {"mode": "retry", "scheduled_time": "2026-12-14T14:00:00Z"}
VERIFY = {"mode": "verify", "scheduled_time": "2026-12-14T15:00:00Z"}
MONDAY = date(2026, 12, 14)
WRITTEN = "2026-12-14T13:05:00+00:00"

DRIFT_KEY = f"reports/flags/drift/week={MONDAY}/flag.json"
DRIFT = {
    "kind": "drift",
    "run_day": MONDAY.isoformat(),
    "columns": ["pm25_lag1", "temp_2m"],
    "count": 2,
    "rule": "D-086",
    "written_at_utc": WRITTEN,
}
DRIFT_TEXT = (
    "The weekly drift check (D-086) for the week ending 2026-12-14 found 2 inputs at or over "
    "their thresholds: pm25_lag1, temp_2m. Its report is in the private bucket under "
    "reports/drift/week=2026-12-14/."
)
RETRAIN_KEY = "reports/flags/retrain/day=2026-12-13/flag.json"
RETRAIN = {
    "kind": "retrain",
    "day": "2026-12-13",
    "streak_start": "2026-11-30",
    "streak_days": 14,
    "rule": "D-087",
    "written_at_utc": WRITTEN,
}
NOTE_KEY = "reports/flags/scoring/forecast_date=2026-12-14/note.json"
NOTE = {
    "kind": "scoring_failed",
    "forecast_date": "2026-12-14",
    "failed": [{"day": "2026-12-12", "error": "ClientError"}],
    "written_at_utc": WRITTEN,
}


@dataclass
class FakeGitHub:
    """GitHub's issues API: creates and lists issues; fails as told, once."""

    issues: list[dict[str, Any]] = field(default_factory=list)
    create_status: int = 201
    raise_before: bool = False
    raise_after: bool = False
    creates: list[dict[str, Any]] = field(default_factory=list)
    headers: list[dict[str, str]] = field(default_factory=list)
    lists: list[dict[str, list[str]]] = field(default_factory=list)

    def post(self, url: str, body: bytes, headers: Mapping[str, str]) -> tuple[int, bytes]:
        assert url == f"https://api.github.com/repos/{REPO}/issues", url
        self.headers.append(dict(headers))
        self.creates.append(json.loads(body))
        if self.raise_before:
            self.raise_before = False
            raise TimeoutError(f"timed out at {url}")
        if self.create_status != 201:
            status, self.create_status = self.create_status, 201
            return status, b'{"message": "no"}'
        issue = {"number": 300 + len(self.issues), **json.loads(body), "created": len(self.creates)}
        self.issues.append(issue)
        if self.raise_after:
            self.raise_after = False
            raise TimeoutError("the reply was lost")
        return 201, json.dumps({"number": issue["number"], "html_url": "h"}).encode()

    def get(self, url: str, headers: Mapping[str, str]) -> tuple[int, bytes]:
        parts = urlsplit(url)
        assert parts.path == f"/repos/{REPO}/issues", url
        query = parse_qs(parts.query)
        self.lists.append(query)
        self.headers.append(dict(headers))
        per_page, page = int(query["per_page"][0]), int(query["page"][0])
        return 200, json.dumps(self.issues[(page - 1) * per_page : page * per_page]).encode()


def config(aws: Aws) -> wd.Config:
    return wd.Config(
        data_bucket=BUCKET,
        topic_arn=aws.topic,
        prefect_key_parameter=PARAM,
        prefect_api_url=API,
        deployment_id="d",
        github_token_parameter=GH_PARAM,
        github_repo=REPO,
        lock_workflow="uv-lock-upgrade.yml",
        issues_token_parameter=ISSUES_PARAM,
    )


def put(aws: Aws, key: str, body: object) -> None:
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    aws.s3.put_object(Bucket=BUCKET, Key=key, Body=raw)


def ready(aws: Aws, day: date = MONDAY) -> None:
    """The day's forecast record and the week's drift summary: only the relay has work."""
    put(aws, record_key(day + timedelta(days=1)), {})
    put(aws, weekly.summary_key(day), {})
    run = {"run_id": 1, "dispatched_utc": "x"}
    put(aws, f"reports/lock-runs/date={day}/dispatch.json", run)
    put(aws, f"reports/lock-runs/date={day}/run.json", run)


def _lock_ok(_url: str, _headers: Mapping[str, str]) -> tuple[int, bytes]:
    run = {"status": "completed", "conclusion": "success"}
    return 200, json.dumps({**run, "path": ".github/workflows/uv-lock-upgrade.yml"}).encode()


def check(  # noqa: PLR0913  (each fault is injected by name)
    aws: Aws,
    github: FakeGitHub,
    *,
    event: Mapping[str, Any] = RETRY,
    now: datetime = NOW,
    s3: Any = None,
    sns: Any = None,
) -> dict[str, Any]:
    def get(url: str, headers: Mapping[str, str]) -> tuple[int, bytes]:
        if "/actions/runs/" in url:
            return _lock_ok(url, headers)
        return github.get(url, headers)

    clients = wd.Clients(
        s3=s3 or aws.s3, ssm=aws.ssm, sns=sns or aws.sns, post=github.post, get=get
    )
    return wd.handle(event, config=config(aws), aws=clients, now=now)


DRILL_KEY = f"reports/flags/drill/drift/week={MONDAY}/flag.json"

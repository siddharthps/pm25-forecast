"""The watchdog's flag relay (#235; D-087, D-088), on moto's fake S3, SSM and SNS and a fake GitHub.

- At each check, every flag file not yet relayed is emailed, and a drift or retrain flag also opens
  a GitHub issue. Each step writes a create-once attempt marker first, then acts, then a done
  marker: two checks, or a check after any one step fails, send each flag at most once.
- A definite refusal is retried at the next check. An email whose outcome is unknown is never
  resent (SNS can't be asked); an issue is looked up on GitHub before any retry.
- A flag file's fields are checked strictly; the email and the issue carry dates, counts, rule
  names and identifier names only. A drill flag says DRILL and keeps its own markers.
- Mondays at 09:00, a missing weekly drift summary emails.
"""

import contextlib
import json
import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast
from urllib.parse import parse_qs, urlsplit

import pytest
from botocore.exceptions import ClientError

from airwatch.forecast.record import record_key
from airwatch.monitoring import flags, retrain, weekly
from airwatch.storage import S3Store
from airwatch.watchdog import handler as wd
from tests.unit.watchdog.moto_aws import (
    BUCKET,
    GH_PARAM,
    GH_TOKEN,
    ISSUES_PARAM,
    ISSUES_TOKEN,
    KEY,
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


@dataclass
class FlakySns:
    """SNS that fails the first email whose subject holds `match`: refused, or outcome unknown."""

    real: Any
    match: str
    how: str
    done: bool = False

    def publish(self, **kwargs: Any) -> Any:
        if self.done or self.match not in kwargs["Subject"]:
            return self.real.publish(**kwargs)
        self.done = True
        if self.how == "refused":
            raise ClientError(
                cast(
                    Any,
                    {"Error": {"Code": "Throttled"}, "ResponseMetadata": {"HTTPStatusCode": 400}},
                ),
                "Publish",
            )
        if self.how == "server error":
            raise ClientError(
                cast(
                    Any,
                    {
                        "Error": {"Code": "InternalError"},
                        "ResponseMetadata": {"HTTPStatusCode": 500},
                    },
                ),
                "Publish",
            )
        if self.how == "sent, reply lost":
            self.real.publish(**kwargs)
        raise TimeoutError("read timed out")


@dataclass
class FailingPut:
    """S3 whose first put to a key matching `pattern` is refused (AccessDenied)."""

    real: Any
    pattern: str
    done: bool = False

    def __getattr__(self, name: str) -> Any:
        return getattr(self.real, name)

    def put_object(self, **kwargs: Any) -> Any:
        if not self.done and re.search(self.pattern, kwargs["Key"]):
            self.done = True
            raise ClientError({"Error": {"Code": "AccessDenied"}}, "PutObject")
        return self.real.put_object(**kwargs)


def _config(aws: Aws) -> wd.Config:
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


def _put(aws: Aws, key: str, body: object) -> None:
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    aws.s3.put_object(Bucket=BUCKET, Key=key, Body=raw)


def _ready(aws: Aws, day: date = MONDAY) -> None:
    """The day's forecast record and the week's drift summary: only the relay has work."""
    _put(aws, record_key(day + timedelta(days=1)), {})
    _put(aws, weekly.summary_key(day), {})
    run = {"run_id": 1, "dispatched_utc": "x"}
    _put(aws, f"reports/lock-runs/date={day}/dispatch.json", run)
    _put(aws, f"reports/lock-runs/date={day}/run.json", run)


def _lock_ok(_url: str, _headers: Mapping[str, str]) -> tuple[int, bytes]:
    run = {"status": "completed", "conclusion": "success"}
    return 200, json.dumps({**run, "path": ".github/workflows/uv-lock-upgrade.yml"}).encode()


def _check(  # noqa: PLR0913  (each fault is injected by name)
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
    return wd.handle(event, config=_config(aws), aws=clients, now=now)


def _flag_emails(aws: Aws) -> list[dict[str, str]]:
    return [e for e in aws.emails() if "watchdog error" not in e["subject"]]


def test_a_drift_flag_is_emailed_and_opens_one_issue(aws: Aws) -> None:
    _ready(aws)
    _put(aws, DRIFT_KEY, DRIFT)
    github = FakeGitHub()
    result = _check(aws, github)
    assert result["flags"] == {
        "drift/week=2026-12-14/flag.json": {"email": "sent", "issue": "opened"}
    }
    [email] = aws.emails()
    assert email["subject"] == "[pm25-forecast] drift flag: 2 inputs drifted (week of 2026-12-14)"
    assert email["message"] == (
        f"{DRIFT_TEXT}\n\nFlag file (private bucket): {DRIFT_KEY}\n"
        "The watchdog opens a GitHub issue for it too."
    )
    [issue] = github.creates
    assert issue == {
        "title": "Drift flag: 2 inputs drifted (week of 2026-12-14)",
        "body": f"{DRIFT_TEXT}\n\nFlag file (private bucket): `{DRIFT_KEY}`\n\n"
        "Opened by the watchdog's flag relay (#235). Close it once the flag is handled.",
    }
    [headers, *_] = github.headers
    assert headers["Authorization"] == f"Bearer {ISSUES_TOKEN}"


def test_a_retrain_flag_is_emailed_and_opens_one_issue(aws: Aws) -> None:
    _ready(aws)
    _put(aws, RETRAIN_KEY, RETRAIN)
    github = FakeGitHub()
    _check(aws, github)
    [email] = aws.emails()
    assert email["subject"] == (
        "[pm25-forecast] retrain flag: the model trailed persistence 14 days (to 2026-12-13)"
    )
    assert "2026-11-30" in email["message"]
    assert "D-087" in email["message"]
    [issue] = github.creates
    assert issue["title"].startswith("Retrain flag: ")


def test_a_scoring_note_is_emailed_and_opens_no_issue(aws: Aws) -> None:
    _ready(aws)
    _put(aws, NOTE_KEY, NOTE)
    github = FakeGitHub()
    result = _check(aws, github)
    assert result["flags"] == {"scoring/forecast_date=2026-12-14/note.json": {"email": "sent"}}
    [email] = aws.emails()
    assert email["subject"] == "[pm25-forecast] scoring failed for 1 day (run of 2026-12-14)"
    assert email["message"] == (
        "The daily run of 2026-12-14 couldn't score these days (D-087):\n2026-12-12: ClientError"
        f"\n\nFlag file (private bucket): {NOTE_KEY}"
    )
    assert github.creates == []
    assert github.headers == [], "no issue, so the token isn't read"


def test_a_scoring_note_of_two_days_lists_each_on_its_own_line(aws: Aws) -> None:
    _ready(aws)
    failed = [{"day": "2026-12-11", "error": "KeyError"}, {"day": "2026-12-12", "error": "X"}]
    _put(aws, NOTE_KEY, {**NOTE, "failed": failed})
    _check(aws, FakeGitHub())
    [email] = aws.emails()
    assert email["subject"] == "[pm25-forecast] scoring failed for 2 days (run of 2026-12-14)"
    assert email["message"].startswith(
        "The daily run of 2026-12-14 couldn't score these days (D-087):\n"
        "2026-12-11: KeyError\n2026-12-12: X\n\n"
    )


def test_a_second_check_sends_nothing(aws: Aws) -> None:
    _ready(aws)
    for key, body in ((DRIFT_KEY, DRIFT), (RETRAIN_KEY, RETRAIN), (NOTE_KEY, NOTE)):
        _put(aws, key, body)
    github = FakeGitHub()
    _check(aws, github)
    assert len(aws.emails()) == 3
    assert _check(aws, github, event=VERIFY, now=LATER)["flags"] == {}
    assert aws.emails() == []
    assert len(github.creates) == 2


def test_no_flags_means_no_github_call(aws: Aws) -> None:
    _ready(aws)
    github = FakeGitHub()
    assert _check(aws, github)["flags"] == {}
    assert (github.creates, github.lists, aws.emails()) == ([], [], [])


def test_the_markers_hold_the_times_and_the_issue_number(aws: Aws) -> None:
    _ready(aws)
    _put(aws, DRIFT_KEY, DRIFT)
    _check(aws, FakeGitHub())
    base = "reports/flag-relay/drift/week=2026-12-14/flag/"
    assert aws.keys("reports/flag-relay/") == [
        f"{base}email-attempt-1.json",
        f"{base}email-done.json",
        f"{base}issue-attempt-1.json",
        f"{base}issue-done.json",
    ]

    def read(name: str) -> Any:
        return json.loads(aws.s3.get_object(Bucket=BUCKET, Key=base + name)["Body"].read())

    assert read("email-attempt-1.json") == {"at_utc": NOW.isoformat()}
    assert read("issue-done.json") == {"number": 300, "at_utc": NOW.isoformat()}


def test_each_marker_is_written_before_its_call(aws: Aws) -> None:
    """Record before the outward action: the attempt marker exists when the call is made."""
    _ready(aws)
    _put(aws, DRIFT_KEY, DRIFT)
    seen: list[list[str]] = []

    @dataclass
    class Spy:
        real: Any

        def publish(self, **kwargs: Any) -> Any:
            seen.append(aws.keys("reports/flag-relay/"))
            return self.real.publish(**kwargs)

    github = FakeGitHub()
    real_post = github.post

    def post(url: str, body: bytes, headers: Mapping[str, str]) -> tuple[int, bytes]:
        seen.append(aws.keys("reports/flag-relay/"))
        return real_post(url, body, headers)

    github.post = post  # type: ignore[method-assign]
    _check(aws, github, sns=Spy(aws.sns))
    base = "reports/flag-relay/drift/week=2026-12-14/flag/"
    assert seen[0] == [f"{base}email-attempt-1.json"]
    assert f"{base}issue-attempt-1.json" in seen[1]
    assert f"{base}issue-done.json" not in seen[1]


def test_a_refused_email_is_retried_once_at_the_next_check(aws: Aws) -> None:
    _ready(aws)
    _put(aws, NOTE_KEY, NOTE)
    github = FakeGitHub()
    flaky = FlakySns(aws.sns, "scoring failed", "refused")
    with pytest.raises(
        wd.WatchdogError, match=r"^the flag relay failed 1 step\(s\), each emailed$"
    ):
        _check(aws, github, sns=flaky)
    [error] = aws.emails()
    assert error["subject"] == "[pm25-forecast] watchdog error"
    assert error["message"] == (
        "The watchdog failed: scoring/forecast_date=2026-12-14/note.json: its email was refused "
        "(Throttled); the next check sends it again"
    )
    base = "reports/flag-relay/scoring/forecast_date=2026-12-14/note/"
    refused = aws.s3.get_object(Bucket=BUCKET, Key=f"{base}email-refused-1.json")
    assert json.loads(refused["Body"].read()) == {"at_utc": NOW.isoformat(), "error": "Throttled"}
    _check(aws, github, event=VERIFY, now=LATER, sns=flaky)
    assert len(_flag_emails(aws)) == 1
    _check(aws, github, event=VERIFY, now=LATER + timedelta(hours=23))
    assert aws.emails() == []


@pytest.mark.parametrize("how", ["sent, reply lost", "not sent", "server error"])
def test_an_email_with_an_unknown_outcome_is_never_resent(aws: Aws, how: str) -> None:
    """SNS can't be asked whether it sent; at most once wins, and the error email names the flag."""
    _ready(aws)
    _put(aws, NOTE_KEY, NOTE)
    github = FakeGitHub()
    with pytest.raises(wd.WatchdogError):
        _check(aws, github, sns=FlakySns(aws.sns, "scoring failed", how))
    emails = aws.emails()
    assert len(_flag_emails_from(emails)) == (1 if how == "sent, reply lost" else 0)
    [error] = [e for e in emails if "watchdog error" in e["subject"]]
    kind = "InternalError" if how == "server error" else "TimeoutError"
    assert error["message"] == (
        "The watchdog failed: scoring/forecast_date=2026-12-14/note.json: its email may not have "
        f"gone out ({kind}). It isn't sent again: read the flag file in the private bucket."
    )
    result = _check(aws, github, event=VERIFY, now=LATER)
    assert result["flags"] == {"scoring/forecast_date=2026-12-14/note.json": {"email": "unknown"}}
    assert aws.emails() == []


def _flag_emails_from(emails: list[dict[str, str]]) -> list[dict[str, str]]:
    return [e for e in emails if "watchdog error" not in e["subject"]]


NO_ANSWER = (
    "GitHub didn't answer (TimeoutError); the next check looks for the issue before opening it"
)


@pytest.mark.parametrize(
    ("fail", "expected"),
    [
        ({"create_status": 422}, "GitHub refused the issue: HTTP 422; the next check tries again"),
        ({"create_status": 502}, "GitHub refused the issue: HTTP 502; the next check tries again"),
        ({"raise_before": True}, NO_ANSWER),
        ({"raise_after": True}, NO_ANSWER),
    ],
    ids=["422", "502", "no-answer", "made-but-reply-lost"],
)
def test_a_failed_issue_is_opened_exactly_once_by_a_later_check(
    aws: Aws, fail: dict[str, Any], expected: str
) -> None:
    _ready(aws)
    _put(aws, DRIFT_KEY, DRIFT)
    github = FakeGitHub(**fail)
    with pytest.raises(wd.WatchdogError):
        _check(aws, github)
    [flag, error] = aws.emails()
    assert flag["subject"].startswith("[pm25-forecast] drift flag")
    assert error["message"] == f"The watchdog failed: drift/week=2026-12-14/flag.json: {expected}"
    result = _check(aws, github, event=VERIFY, now=LATER)
    outcome = "found" if fail.get("raise_after") else "opened"
    assert result["flags"] == {"drift/week=2026-12-14/flag.json": {"issue": outcome}}
    assert len(github.issues) == 1
    assert aws.emails() == []
    _check(aws, github, event=VERIFY, now=LATER + timedelta(hours=23))
    assert len(github.issues) == 1


def test_the_lookup_starts_before_the_first_attempt_and_skips_other_items(aws: Aws) -> None:
    _ready(aws)
    _put(aws, DRIFT_KEY, DRIFT)
    github = FakeGitHub(raise_after=True)
    github.issues = [
        {"number": 1, "title": "x", "body": None},
        {
            "number": 2,
            "title": "pr",
            "body": f"Flag file (private bucket): `{DRIFT_KEY}`",
            "pull_request": {},
        },
        *({"number": 10 + i, "title": "t", "body": "other"} for i in range(150)),
    ]
    with pytest.raises(wd.WatchdogError):
        _check(aws, github)
    assert _check(aws, github, event=VERIFY, now=LATER)["flags"] == {
        "drift/week=2026-12-14/flag.json": {"issue": "found"}
    }
    assert len(github.issues) == 153
    base = "reports/flag-relay/drift/week=2026-12-14/flag/"
    done = json.loads(aws.s3.get_object(Bucket=BUCKET, Key=f"{base}issue-done.json")["Body"].read())
    assert done == {"number": github.issues[-1]["number"], "at_utc": LATER.isoformat()}, (
        "the issue, never the pull request"
    )
    first, second = github.lists
    assert (first["state"], first["per_page"], first["page"]) == (["all"], ["100"], ["1"])
    assert first["since"] == ["2026-12-14T13:55:30Z"]
    assert second["page"] == ["2"]


def _after_a_lost_reply(aws: Aws, github: FakeGitHub) -> None:
    _ready(aws)
    _put(aws, DRIFT_KEY, DRIFT)
    github.raise_after = True
    with pytest.raises(wd.WatchdogError):
        _check(aws, github)
    aws.emails()


@pytest.mark.parametrize("answer", ["raises", "503"])
def test_a_failed_lookup_opens_nothing_and_emails(aws: Aws, answer: str) -> None:
    github = FakeGitHub()
    _after_a_lost_reply(aws, github)

    def get(url: str, headers: Mapping[str, str]) -> tuple[int, bytes]:
        if answer == "raises":
            raise TimeoutError(f"timed out at {url} with {headers}")
        return 503, b"{}"

    clients = wd.Clients(s3=aws.s3, ssm=aws.ssm, sns=aws.sns, post=github.post, get=get)
    event = {"mode": "retry", "scheduled_time": "2026-12-15T14:00:00Z"}
    _put(aws, record_key(date(2026, 12, 16)), {})
    with pytest.raises(wd.WatchdogError):
        wd.handle(event, config=_config(aws), aws=clients, now=LATER + timedelta(days=1))
    [error] = aws.emails()
    expected = (
        "GitHub didn't answer the issue lookup: TimeoutError"
        if answer == "raises"
        else "GitHub refused the issue lookup: HTTP 503"
    )
    assert expected in error["message"]
    assert ISSUES_TOKEN not in error["message"]
    assert len(github.issues) == 1


def test_an_issue_attempt_claimed_by_another_check_is_left_to_it(aws: Aws) -> None:
    _ready(aws)
    _put(aws, DRIFT_KEY, DRIFT)
    _put(aws, "reports/flag-relay/drift/week=2026-12-14/flag/email-done.json", {})
    base = "reports/flag-relay/drift/week=2026-12-14/flag/"

    @dataclass
    class Racing:
        real: Any

        def __getattr__(self, name: str) -> Any:
            return getattr(self.real, name)

        def put_object(self, **kwargs: Any) -> Any:
            if kwargs["Key"] == f"{base}issue-attempt-1.json":
                self.real.put_object(Bucket=BUCKET, Key=kwargs["Key"], Body=b"{}")
            return self.real.put_object(**kwargs)

    github = FakeGitHub()
    result = _check(aws, github, s3=Racing(aws.s3))
    assert result["flags"] == {"drift/week=2026-12-14/flag.json": {"issue": "claimed"}}
    assert github.creates == []


@pytest.mark.parametrize("reply", [b"{}", b'{"number": "x"}', b"[]"])
def test_a_create_reply_without_a_number_emails(aws: Aws, reply: bytes) -> None:
    _ready(aws)
    _put(aws, DRIFT_KEY, DRIFT)
    github = FakeGitHub()

    def post(url: str, body: bytes, headers: Mapping[str, str]) -> tuple[int, bytes]:
        github.post(url, body, headers)
        return 201, reply

    clients = wd.Clients(s3=aws.s3, ssm=aws.ssm, sns=aws.sns, post=post, get=github.get)
    with pytest.raises(wd.WatchdogError):
        wd.handle(RETRY, config=_config(aws), aws=clients, now=NOW)
    errors = [e for e in aws.emails() if "watchdog error" in e["subject"]]
    assert [e["message"] for e in errors] == [
        "The watchdog failed: drift/week=2026-12-14/flag.json: GitHub's reply named no issue number"
    ]


def test_a_lookup_past_its_page_limit_fails_without_opening(aws: Aws) -> None:
    _ready(aws)
    _put(aws, DRIFT_KEY, DRIFT)
    github = FakeGitHub(raise_before=True)
    github.issues = [{"number": i, "body": ""} for i in range(wd.ISSUE_PAGE * wd.MAX_ISSUE_PAGES)]
    with pytest.raises(wd.WatchdogError):
        _check(aws, github)
    aws.emails()
    with pytest.raises(wd.WatchdogError):
        _check(aws, github, event=VERIFY, now=LATER)
    [error] = aws.emails()
    assert error["message"] == (
        "The watchdog failed: more than 1000 issues to search since 2026-12-14T13:55:30Z; "
        "open the flag's issue by hand"
    )
    assert len(github.creates) == 1


def test_the_lookup_reads_every_page_up_to_its_limit(aws: Aws) -> None:
    """The lost issue is the 950th item: on the last page the lookup may read."""
    github = FakeGitHub()
    github.issues = [{"number": i, "body": "other"} for i in range(949)]
    _after_a_lost_reply(aws, github)
    result = _check(aws, github, event=VERIFY, now=LATER)
    assert result["flags"] == {"drift/week=2026-12-14/flag.json": {"issue": "found"}}
    assert [q["page"] for q in github.lists] == [[str(p)] for p in range(1, 11)]
    assert len(github.issues) == 950


@pytest.mark.parametrize(
    "pattern",
    [
        r"/email-attempt-1\.json$",
        r"/email-done\.json$",
        r"/issue-attempt-1\.json$",
        r"/issue-done\.json$",
    ],
)
def test_a_failed_marker_write_never_sends_twice(aws: Aws, pattern: str) -> None:
    _ready(aws)
    _put(aws, DRIFT_KEY, DRIFT)
    github = FakeGitHub()
    s3 = FailingPut(aws.s3, pattern)
    with pytest.raises(wd.WatchdogError):
        _check(aws, github, s3=s3)
    assert any("AccessDenied" in e["message"] for e in aws.emails())
    for hours in (1, 24, 25):
        with contextlib.suppress(wd.WatchdogError):
            _check(aws, github, event=VERIFY, now=NOW + timedelta(hours=hours), s3=s3)
    sent = [e for e in aws.emails() if e["subject"].startswith("[pm25-forecast] drift flag")]
    assert len(sent) <= 1
    assert len(github.issues) == 1


def test_a_step_claimed_by_another_check_is_left_to_it(aws: Aws) -> None:
    _ready(aws)
    _put(aws, DRIFT_KEY, DRIFT)
    base = "reports/flag-relay/drift/week=2026-12-14/flag/"
    calls = 0

    @dataclass
    class Racing:
        """Another check writes the same attempt marker first."""

        real: Any

        def __getattr__(self, name: str) -> Any:
            return getattr(self.real, name)

        def put_object(self, **kwargs: Any) -> Any:
            nonlocal calls
            if kwargs["Key"] == f"{base}email-attempt-1.json" and calls == 0:
                calls += 1
                self.real.put_object(Bucket=BUCKET, Key=kwargs["Key"], Body=b"{}")
            return self.real.put_object(**kwargs)

    github = FakeGitHub()
    result = _check(aws, github, s3=Racing(aws.s3))
    assert result["flags"]["drift/week=2026-12-14/flag.json"]["email"] == "claimed"
    assert _flag_emails(aws) == []


def test_a_missing_issues_token_fails_closed_after_the_email(aws: Aws) -> None:
    _ready(aws)
    _put(aws, DRIFT_KEY, DRIFT)
    aws.ssm.delete_parameter(Name=ISSUES_PARAM)
    github = FakeGitHub()
    with pytest.raises(wd.WatchdogError):
        _check(aws, github)
    [flag, error] = aws.emails()
    assert flag["subject"].startswith("[pm25-forecast] drift flag")
    assert "couldn't read the GitHub issues token: ParameterNotFound" in error["message"]
    assert github.creates == []


def test_every_failing_flag_is_emailed_and_the_others_still_go(aws: Aws) -> None:
    _ready(aws)
    _put(aws, DRIFT_KEY, DRIFT)
    _put(aws, "reports/flags/retrain/day=2026-12-12/flag.json", b"not json")
    _put(aws, NOTE_KEY, NOTE)
    with pytest.raises(wd.WatchdogError, match=r"failed 2 step\(s\)"):
        _check(aws, FakeGitHub(create_status=500))
    subjects = sorted(e["subject"] for e in aws.emails())
    assert sum("watchdog error" in s for s in subjects) == 2
    assert sum("drift flag" in s for s in subjects) == 1
    assert sum("scoring failed" in s for s in subjects) == 1


@dataclass
class RefusingGitHub(FakeGitHub):
    """GitHub that refuses every issue, not just the first."""

    def post(self, url: str, body: bytes, headers: Mapping[str, str]) -> tuple[int, bytes]:
        assert url == f"https://api.github.com/repos/{REPO}/issues", url
        self.headers.append(dict(headers))
        self.creates.append(json.loads(body))
        return 500, b'{"message": "no"}'


def test_a_failed_relay_logs_every_flags_outcome(
    aws: Aws, caplog: pytest.LogCaptureFixture
) -> None:
    """The error says only how many failed; the log says which flag and which step."""
    caplog.set_level(logging.INFO, logger=wd.__name__)
    _ready(aws)
    _put(aws, DRIFT_KEY, DRIFT)
    _put(aws, RETRAIN_KEY, RETRAIN)
    _put(aws, "reports/flags/retrain/day=2026-12-12/flag.json", b"not json")
    github = RefusingGitHub()
    with pytest.raises(
        wd.WatchdogError, match=r"^the flag relay failed 3 step\(s\), each emailed$"
    ):
        _check(aws, github)
    assert len(github.creates) == 2
    [logged] = [r.getMessage() for r in caplog.records if r.getMessage().startswith("flag relay ")]
    assert json.loads(logged.removeprefix("flag relay ")) == {
        "flags": {
            "drift/week=2026-12-14/flag.json": {"email": "sent", "issue": "failed"},
            "retrain/day=2026-12-12/flag.json": {"file": "refused"},
            "retrain/day=2026-12-13/flag.json": {"email": "sent", "issue": "failed"},
        }
    }


def test_a_relayed_flag_never_stops_the_ones_after_it(aws: Aws) -> None:
    _ready(aws)
    _put(aws, DRIFT_KEY, DRIFT)
    for step in ("email", "issue"):
        _put(aws, f"reports/flag-relay/drift/week=2026-12-14/flag/{step}-done.json", {})
    _put(aws, RETRAIN_KEY, RETRAIN)
    github = FakeGitHub()
    result = _check(aws, github)
    assert result["flags"] == {
        "retrain/day=2026-12-13/flag.json": {"email": "sent", "issue": "opened"}
    }
    assert len(aws.emails()) == 1


def test_a_failing_drill_step_says_drill_in_its_error(aws: Aws) -> None:
    _ready(aws)
    _put(aws, DRILL_KEY, DRIFT)
    with pytest.raises(wd.WatchdogError):
        _check(aws, FakeGitHub(create_status=500))
    subjects = [e["subject"] for e in aws.emails()]
    assert "[pm25-forecast] DRILL watchdog error" in subjects
    assert "[pm25-forecast] watchdog error" not in subjects


def test_only_an_aws_answer_of_4xx_is_a_refusal() -> None:
    def error(response: dict[str, Any]) -> ClientError:
        return ClientError(cast(Any, response), "Publish")

    assert wd._refused(error({"Error": {"Code": "X"}, "ResponseMetadata": {"HTTPStatusCode": 400}}))
    assert not wd._refused(error({"Error": {"Code": "X"}}))
    assert not wd._refused(error({"Error": {"Code": "X"}, "ResponseMetadata": {}}))
    assert not wd._refused(TimeoutError("no response"))


def _refused(aws: Aws, key: str, body: object) -> str:
    _ready(aws)
    _put(aws, key, body)
    github = FakeGitHub()
    with pytest.raises(wd.WatchdogError):
        _check(aws, github)
    [error] = aws.emails()
    assert github.creates == []
    assert aws.keys("reports/flag-relay/") == []
    return error["message"]


NAMES = "columns isn't a list of distinct names"
NOT_UTC = "written_at_utc isn't a UTC time"
DRIFT_FIELDS = "its fields aren't a drift file's"


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"columns": ["pm25 = 35.2", "temp_2m"]}, NAMES),
        ({"columns": []}, NAMES),
        ({"columns": ["temp_2m", "temp_2m"]}, NAMES),
        ({"columns": "temp_2m"}, NAMES),
        ({"count": 3}, "count isn't the number of columns"),
        ({"count": True}, "count isn't a positive whole number"),
        ({"rule": "drift rule"}, "rule isn't a decision's number"),
        ({"run_day": "2026-12-07"}, "run_day isn't the day in its key"),
        ({"run_day": 20261214}, "run_day isn't a date"),
        ({"run_day": "2026-02-30"}, "run_day isn't a date"),
        ({"written_at_utc": "2026-12-14T13:05:00"}, NOT_UTC),
        ({"written_at_utc": "soon"}, NOT_UTC),
        ({"written_at_utc": 35.2}, NOT_UTC),
        ({"value": 35.2}, DRIFT_FIELDS),
        ({"kind": "retrain"}, DRIFT_FIELDS),
    ],
)
def test_a_drift_flag_out_of_shape_is_refused_by_field_never_by_value(
    aws: Aws, change: dict[str, Any], why: str
) -> None:
    message = _refused(aws, DRIFT_KEY, {**DRIFT, **change})
    assert message == f"The watchdog failed: drift/week=2026-12-14/flag.json: {why}"


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"streak_start": "2026-12-14"}, "streak_start isn't before the flagged day"),
        ({"streak_start": "2026-12-13"}, "streak_start isn't before the flagged day"),
        ({"streak_days": 0}, "streak_days isn't a positive whole number"),
        ({"streak_days": "14"}, "streak_days isn't a positive whole number"),
        ({"day": "2026-12-12"}, "day isn't the day in its key"),
    ],
)
def test_a_retrain_flag_out_of_shape_is_refused(aws: Aws, change: dict[str, Any], why: str) -> None:
    message = _refused(aws, RETRAIN_KEY, {**RETRAIN, **change})
    assert message == f"The watchdog failed: retrain/day=2026-12-13/flag.json: {why}"


SHAPE = "failed isn't a list of days and errors"
BAD_ERROR = "failed holds an error that isn't a type name"


@pytest.mark.parametrize(
    ("failed", "why"),
    [
        ([], SHAPE),
        ([{"day": "2026-12-12"}], SHAPE),
        ([{"day": "2026-12-12", "error": "KeyError", "value": 35.2}], SHAPE),
        (["x"], SHAPE),
        ("x", SHAPE),
        ([{"day": "2026-12-12", "error": "35.2 µg"}], BAD_ERROR),
        ([{"day": "the 12th", "error": "KeyError"}], "day isn't a date"),
    ],
)
def test_a_scoring_note_out_of_shape_is_refused(aws: Aws, failed: object, why: str) -> None:
    message = _refused(aws, NOTE_KEY, {**NOTE, "failed": failed})
    assert message == f"The watchdog failed: scoring/forecast_date=2026-12-14/note.json: {why}"


@pytest.mark.parametrize(
    "key",
    [
        "reports/flags/drift/week=2026-12-14/flag.txt",
        "reports/flags/drift/week=2026-13-14/flag.json",
        "reports/flags/scoring/forecast_date=2026-12-14/flag.json",
        "reports/flags/other/day=2026-12-14/flag.json",
        "reports/flags/drill/drill/drift/week=2026-12-14/flag.json",
    ],
)
def test_an_unknown_file_under_the_flags_is_refused_by_key(aws: Aws, key: str) -> None:
    name = key.removeprefix("reports/flags/")
    expected = f"The watchdog failed: {name}: not a flag file this relay knows"
    assert _refused(aws, key, DRIFT) == expected


def test_a_file_that_isnt_json_is_refused(aws: Aws) -> None:
    assert _refused(aws, DRIFT_KEY, b"\xff not json") == (
        "The watchdog failed: drift/week=2026-12-14/flag.json: isn't JSON"
    )


DRILL_KEY = f"reports/flags/drill/drift/week={MONDAY}/flag.json"


def test_a_drill_flag_says_drill_and_keeps_its_own_markers(aws: Aws) -> None:
    _ready(aws)
    _put(aws, DRILL_KEY, DRIFT)
    github = FakeGitHub()
    _check(aws, github)
    [email] = aws.emails()
    assert email["subject"].startswith("[pm25-forecast] DRILL drift flag")
    [issue] = github.creates
    assert issue["title"].startswith("[DRILL] Drift flag")
    assert all("/drill/" in k for k in aws.keys("reports/flag-relay/"))
    _put(aws, DRIFT_KEY, DRIFT)
    _check(aws, github, event=VERIFY, now=LATER)
    [real] = aws.emails()
    assert real["subject"].startswith("[pm25-forecast] drift flag")
    assert len(github.creates) == 2


def test_a_failing_drill_flag_says_drill_in_its_error(aws: Aws) -> None:
    _ready(aws)
    _put(aws, DRILL_KEY, {**DRIFT, "count": 9})
    with pytest.raises(wd.WatchdogError):
        _check(aws, FakeGitHub())
    [error] = aws.emails()
    assert error["subject"] == "[pm25-forecast] DRILL watchdog error"


@pytest.mark.usefixtures("lambda_logging")
def test_the_issues_token_never_reaches_an_email_or_log(
    aws: Aws, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    _ready(aws)
    _put(aws, DRIFT_KEY, DRIFT)
    for github in (FakeGitHub(create_status=401), FakeGitHub(raise_before=True), FakeGitHub()):
        with contextlib.suppress(wd.WatchdogError):
            _check(aws, github, event=VERIFY, now=LATER)
    text = json.dumps(aws.emails()) + caplog.text
    assert ISSUES_TOKEN not in text
    assert GH_TOKEN not in text
    assert KEY not in text


@pytest.fixture
def lambda_logging() -> Any:
    names = ["", *wd.SDK_LOGGERS]
    saved = {n: logging.getLogger(n).level for n in names}
    wd.configure_logging()
    yield
    for n, level in saved.items():
        logging.getLogger(n).setLevel(level)


def test_a_failed_relay_never_skips_the_forecast_retry(aws: Aws) -> None:
    _put(aws, DRIFT_KEY, {**DRIFT, "count": 9})
    prefect_calls: list[str] = []
    github = FakeGitHub()

    def post(url: str, body: bytes, headers: Mapping[str, str]) -> tuple[int, bytes]:
        if url.startswith(API):
            prefect_calls.append(url)
            return 201, b'{"name": "n"}'
        return github.post(url, body, headers)

    clients = wd.Clients(s3=aws.s3, ssm=aws.ssm, sns=aws.sns, post=post, get=github.get)
    at = datetime(2026, 12, 15, 14, tzinfo=UTC)
    event = {"mode": "retry", "scheduled_time": "2026-12-15T14:00:00Z"}
    with pytest.raises(wd.WatchdogError, match="flag relay"):
        wd.handle(event, config=_config(aws), aws=clients, now=at)
    assert len(prefect_calls) == 1


def test_a_failed_forecast_check_never_skips_the_relay(aws: Aws) -> None:
    _put(aws, DRIFT_KEY, DRIFT)
    github = FakeGitHub()

    def post(url: str, body: bytes, headers: Mapping[str, str]) -> tuple[int, bytes]:
        if url.startswith(API):
            return 500, b"{}"
        return github.post(url, body, headers)

    clients = wd.Clients(s3=aws.s3, ssm=aws.ssm, sns=aws.sns, post=post, get=github.get)
    event = {"mode": "retry", "scheduled_time": "2026-12-15T14:00:00Z"}
    at = datetime(2026, 12, 15, 14, tzinfo=UTC)
    with pytest.raises(wd.WatchdogError, match="Prefect refused"):
        wd.handle(event, config=_config(aws), aws=clients, now=at)
    assert len(github.issues) == 1


def test_monday_0900_without_the_drift_summary_emails_and_starts_nothing(aws: Aws) -> None:
    _ready(aws)
    aws.s3.delete_object(Bucket=BUCKET, Key=weekly.summary_key(MONDAY))
    github = FakeGitHub()
    result = _check(aws, github, event=VERIFY, now=LATER)
    assert result["drift"] == "missing"
    [email] = aws.emails()
    assert email["subject"] == "[pm25-forecast] weekly drift check missing (2026-12-14)"
    assert "weekly-drift" in email["message"]
    assert github.creates == []


def test_monday_0900_with_the_drift_summary_is_silent(aws: Aws) -> None:
    _ready(aws)
    assert _check(aws, FakeGitHub(), event=VERIFY, now=LATER)["drift"] == "present"
    assert aws.emails() == []


def test_the_drift_summary_is_checked_only_on_monday_at_0900(aws: Aws) -> None:
    _ready(aws, date(2026, 12, 15))
    tuesday = {"mode": "verify", "scheduled_time": "2026-12-15T15:00:00Z"}
    at = datetime(2026, 12, 15, 15, tzinfo=UTC)
    assert _check(aws, FakeGitHub(), event=tuesday, now=at)["drift"] == "not due"
    _ready(aws)
    aws.s3.delete_object(Bucket=BUCKET, Key=weekly.summary_key(MONDAY))
    assert "drift" not in _check(aws, FakeGitHub(), event=RETRY)
    assert aws.emails() == []


def test_a_drill_verify_on_monday_says_drill_when_the_summary_is_missing(aws: Aws) -> None:
    _put(aws, record_key(MONDAY + timedelta(days=1)), {})
    _put(aws, f"reports/lock-runs/date={MONDAY}/run-drill.json", {"run_id": 1})
    drill = {**VERIFY, "drill": True}
    _check(aws, FakeGitHub(), event=drill, now=datetime(2026, 12, 13, 20, tzinfo=UTC))
    [email] = aws.emails()
    assert email["subject"] == "[pm25-forecast] DRILL weekly drift check missing (2026-12-14)"


def test_it_uses_the_pipelines_keys() -> None:
    assert wd.FLAGS_PREFIX == flags.PREFIX
    assert wd.drift_summary_key(MONDAY) == weekly.summary_key(MONDAY)
    assert not wd.RELAY_PREFIX.startswith(flags.PREFIX)


def test_it_relays_the_files_the_pipeline_writes(aws: Aws) -> None:
    """The real writers' bodies, under their real keys: drift, retrain and a scoring note."""
    _ready(aws)
    store = S3Store(aws.s3, BUCKET)
    written = datetime(2026, 12, 14, 13, 5, tzinfo=UTC)
    summary = {"run_day": MONDAY.isoformat(), "drifted": ["pm25_lag1"], "decision": "D-086"}
    store.create_if_absent(
        weekly.flag_key(MONDAY), json.dumps(weekly._flag_body(summary, written)).encode()
    )
    flag = retrain.RetrainFlag(day=date(2026, 12, 13), streak_start=date(2026, 11, 30))
    store.create_if_absent(
        flags.retrain_key(flag.day), json.dumps(flags._retrain_body(flag, written)).encode()
    )
    note = flags._note_body(MONDAY, [(date(2026, 12, 12), "KeyError")], written)
    store.create_if_absent(flags.note_key(MONDAY), json.dumps(note).encode())
    github = FakeGitHub()
    result = _check(aws, github)
    assert sorted(result["flags"]) == [
        "drift/week=2026-12-14/flag.json",
        "retrain/day=2026-12-13/flag.json",
        "scoring/forecast_date=2026-12-14/note.json",
    ]
    assert len(aws.emails()) == 3
    assert len(github.creates) == 2

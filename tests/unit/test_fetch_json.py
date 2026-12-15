"""fetch_json (#9): retries, gives up cleanly, and never leaks credentials (fake transport)."""

import logging
from collections.abc import Callable

import httpx
import pytest

from airwatch.observations.metadata import FetchError, fetch_json, fetch_response

SECRET = {"email": "someone@example.invalid", "key": "key-value-3c9d"}
URL = "https://aqs.example.invalid/data/api/list/cbsas"


def client_from(responses: list[int | Exception]) -> tuple[httpx.Client, list[httpx.Request]]:
    """A client whose transport plays `responses` in order: a status code, or an exception."""
    seen: list[httpx.Request] = []
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        nxt = queue.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return httpx.Response(nxt, json={"Data": ["ok"]} if nxt == 200 else {"error": "x"})

    return httpx.Client(transport=httpx.MockTransport(handler)), seen


def test_success_returns_the_json() -> None:
    client, seen = client_from([200])
    assert fetch_json(client, URL, SECRET, backoff_s=0) == {"Data": ["ok"]}
    assert len(seen) == 1


@pytest.mark.parametrize("first", [500, 502, 503, 429, httpx.ConnectError("boom")])
def test_retryable_failures_are_retried(first: int | Exception) -> None:
    client, seen = client_from([first, 200])
    assert fetch_json(client, URL, SECRET, backoff_s=0) == {"Data": ["ok"]}
    assert len(seen) == 2


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_client_errors_are_not_retried(status: int) -> None:
    client, seen = client_from([status])
    with pytest.raises(RuntimeError, match=str(status)):
        fetch_json(client, URL, SECRET, backoff_s=0)
    assert len(seen) == 1


def test_gives_up_after_the_last_attempt() -> None:
    client, seen = client_from([503, 503, 503])
    with pytest.raises(RuntimeError, match="after 3 attempt"):
        fetch_json(client, URL, SECRET, attempts=3, backoff_s=0)
    assert len(seen) == 3


def test_a_successful_request_logs_no_url_or_credentials(caplog: pytest.LogCaptureFixture) -> None:
    client, _ = client_from([200])
    with caplog.at_level(logging.DEBUG):
        fetch_json(client, URL, SECRET, backoff_s=0)
    for secret in [*SECRET.values(), URL, "aqs.example.invalid"]:
        assert secret not in caplog.text


@pytest.mark.parametrize(
    "responses",
    [[401], [503, 503], [httpx.ConnectError("boom"), httpx.ConnectError("boom")]],
)
def test_failures_never_show_the_url_or_credentials(
    responses: list[int | Exception], caplog: pytest.LogCaptureFixture
) -> None:
    client, _ = client_from(responses)
    with caplog.at_level(logging.DEBUG), pytest.raises(RuntimeError) as info:
        fetch_json(client, URL, SECRET, attempts=2, backoff_s=0)
    shown = str(info.value) + caplog.text + repr(info.value.__cause__)
    for secret in [*SECRET.values(), URL, "aqs.example.invalid"]:
        assert secret not in shown
    assert info.value.__cause__ is None


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Every retry wait, recorded instead of slept."""
    waits: list[float] = []
    monkeypatch.setattr("airwatch.observations.metadata.time.sleep", waits.append)
    return waits


@pytest.mark.parametrize("fetch", [fetch_json, fetch_response])
def test_by_default_four_attempts_waiting_longer_each_time(
    fetch: Callable[..., object], sleeps: list[float]
) -> None:
    client, seen = client_from([503, 503, 503, 503])
    with pytest.raises(FetchError, match=r"after 4 attempt\(s\)"):
        fetch(client, URL, SECRET)
    assert len(seen) == 4
    assert sleeps == [5.0, 10.0, 15.0]


@pytest.mark.parametrize(
    ("responses", "message", "status"),
    [
        ([503, 503], "request failed after 2 attempt(s): HTTPStatusError, 503", 503),
        (
            [httpx.ConnectError("boom"), httpx.ConnectError("boom")],
            "request failed after 2 attempt(s): ConnectError, -",
            None,
        ),
    ],
    ids=["http", "network"],
)
def test_a_failure_names_its_type_and_status(
    responses: list[int | Exception], message: str, status: int | None
) -> None:
    client, _ = client_from(responses)
    with pytest.raises(FetchError) as caught:
        fetch_json(client, URL, SECRET, attempts=2, backoff_s=0)
    assert str(caught.value) == message
    assert caught.value.status == status


def test_each_retry_is_logged_by_type_and_status(caplog: pytest.LogCaptureFixture) -> None:
    client, _ = client_from([503, httpx.ConnectError("boom"), 200])
    with caplog.at_level(logging.WARNING, logger="airwatch.observations.metadata"):
        fetch_json(client, URL, SECRET, backoff_s=0)
    assert [r.getMessage() for r in caplog.records] == [
        "attempt 1 failed (HTTPStatusError, 503); retrying",
        "attempt 2 failed (ConnectError, -); retrying",
    ]


def test_the_http_libraries_loggers_are_held_at_warning() -> None:
    names = ("httpx", "httpcore", "")
    before = {n: logging.getLogger(n).level for n in names}
    try:
        for n in names:
            logging.getLogger(n).setLevel(logging.NOTSET)
        client, _ = client_from([200])
        fetch_json(client, URL, SECRET, backoff_s=0)
        after = {n: logging.getLogger(n).level for n in names}
    finally:
        for n, level in before.items():
            logging.getLogger(n).setLevel(level)
    assert after == {"httpx": logging.WARNING, "httpcore": logging.WARNING, "": logging.NOTSET}


def test_the_wait_given_is_the_wait_used(sleeps: list[float]) -> None:
    client, _ = client_from([503, 503, 200])
    assert fetch_json(client, URL, SECRET, backoff_s=0.25) == {"Data": ["ok"]}
    assert sleeps == [0.25, 0.5]


@pytest.mark.parametrize("fetch", [fetch_json, fetch_response])
@pytest.mark.parametrize("attempts", [0, -1])
def test_fewer_than_one_attempt_is_refused_before_any_request(
    fetch: Callable[..., object], attempts: int
) -> None:
    client, seen = client_from([200])
    with pytest.raises(ValueError, match=rf"^attempts must be at least 1, got {attempts}$"):
        fetch(client, URL, SECRET, attempts=attempts, backoff_s=0)
    assert seen == []


def test_one_attempt_is_allowed_and_never_retried() -> None:
    client, seen = client_from([503, 200])
    with pytest.raises(
        FetchError, match=r"^request failed after 1 attempt\(s\): HTTPStatusError, 503$"
    ):
        fetch_json(client, URL, SECRET, attempts=1, backoff_s=0)
    assert len(seen) == 1

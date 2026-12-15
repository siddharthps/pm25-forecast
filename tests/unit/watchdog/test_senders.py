"""The watchdog's two HTTP senders (#335): `_urllib_post` and `_urllib_get`.

- A reply's status and body come back as they are.
- An HTTP error status comes back as that status with an empty JSON body, never raised: the
  handler tells "GitHub refused" (retry next check) from "GitHub didn't answer" (look for the
  issue before opening it), so a refusal must not look like no answer.
- Any other failure (no connection, a timeout) is raised, so it reads as no answer.
- Each request goes to the given URL with its method, body and headers, and has the timeout.

`urllib.request.urlopen` is swapped for a fake; no socket opens.
"""

from __future__ import annotations

import io
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any

import pytest

from airwatch.watchdog import handler

URL = "https://api.github.com/repos/o/r/issues"
HEADERS = {"Authorization": "Bearer t", "Accept": "application/vnd.github+json"}


class Reply:
    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> Reply:
        return self

    def __exit__(self, *_: object) -> None:
        return None


@pytest.fixture
def urlopen(
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[[Reply | Exception], list[tuple[urllib.request.Request, Any]]]:
    def install(answer: Reply | Exception) -> list[tuple[urllib.request.Request, Any]]:
        asked: list[tuple[urllib.request.Request, Any]] = []

        def fake(request: urllib.request.Request, *, timeout: Any) -> Reply:
            asked.append((request, timeout))
            if isinstance(answer, Exception):
                raise answer
            return answer

        monkeypatch.setattr(urllib.request, "urlopen", fake)
        return asked

    return install


def _http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(URL, code, "refused", {}, io.BytesIO(b'{"message": "x"}'))  # type: ignore[arg-type]


def _headers(request: urllib.request.Request) -> dict[str, str]:
    return {k.lower(): v for k, v in request.header_items()}


def test_a_post_sends_its_body_and_headers_with_the_timeout(urlopen: Any) -> None:
    asked = urlopen(Reply(201, b'{"number": 7}'))
    assert handler._urllib_post(URL, b'{"title": "t"}', HEADERS) == (201, b'{"number": 7}')
    [(request, timeout)] = asked
    assert (request.full_url, request.get_method(), request.data) == (
        URL,
        "POST",
        b'{"title": "t"}',
    )
    assert _headers(request) == {k.lower(): v for k, v in HEADERS.items()}
    assert timeout == handler.HTTP_TIMEOUT_S


def test_a_get_sends_its_headers_with_the_timeout(urlopen: Any) -> None:
    asked = urlopen(Reply(200, b"[]"))
    assert handler._urllib_get(URL, HEADERS) == (200, b"[]")
    [(request, timeout)] = asked
    assert (request.full_url, request.get_method(), request.data) == (URL, "GET", None)
    assert _headers(request) == {k.lower(): v for k, v in HEADERS.items()}
    assert timeout == handler.HTTP_TIMEOUT_S


@pytest.mark.parametrize("code", [401, 422, 503])
def test_an_http_error_comes_back_as_its_status(urlopen: Any, code: int) -> None:
    urlopen(_http_error(code))
    assert handler._urllib_post(URL, b"{}", HEADERS) == (code, b"{}")
    assert handler._urllib_get(URL, HEADERS) == (code, b"{}")


def test_no_answer_is_raised(urlopen: Any) -> None:
    urlopen(urllib.error.URLError("timed out"))
    with pytest.raises(urllib.error.URLError, match="timed out"):
        handler._urllib_post(URL, b"{}", HEADERS)
    with pytest.raises(urllib.error.URLError, match="timed out"):
        handler._urllib_get(URL, HEADERS)

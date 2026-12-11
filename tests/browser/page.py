"""The page in headless Chromium, served with its data from one local origin (#280, D-098).

- **Served as deployed:** the Pages builder's three files, byte for byte, and the pipeline's
  public files under `data/`, all from one `127.0.0.1` origin. The page opens with
  `?data=/data/`, so its own CSP (`'self'`, never bypassed) allows every request it makes.
- **Nothing leaves this PC:** any request to another origin is aborted and recorded, so the
  live bucket is never read, and a test fails on it.
- **Problems are collected:** console errors (Chromium logs a CSP refusal as one), uncaught
  page errors and any response of 400 or more.
- **The checks:** the document's scroll width against its client width, at a viewport set
  in CSS pixels (not a window, which headless browsers hold to a minimum width, D-036); each
  table's scroll box the same way at desktop width (D-099); and axe-core on the WCAG 2.0 to 2.2
  A and AA rules.
"""

import json
import shutil
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import partial
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from axe_playwright_python.sync_playwright import Axe
from playwright.sync_api import Browser, BrowserContext, ConsoleMessage, Page, Response, Route

from airwatch.devtools.pages_artifact import PAGE_FILES
from tests.browser import payloads
from tests.repo_config import ROOT

SITE = ROOT / "site"
ARTIFACTS = ROOT / "data" / "reports" / "browser"
DATA = "data"
PHONE_WIDTHS = (360, 320)
DESKTOP_WIDTH = 1280
WIDTHS = (*PHONE_WIDTHS, DESKTOP_WIDTH)
HEIGHT = 800
LOAD_TIMEOUT_MS = 10_000
WCAG_TAGS = ("wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa")
AXE_OPTIONS = {
    "runOnly": {"type": "tag", "values": list(WCAG_TAGS)},
    "resultTypes": ["violations", "incomplete"],
}


def stage(folder: Path) -> None:
    """The page's files as Pages deploys them, and the public files under `data/`."""
    for name in PAGE_FILES:
        shutil.copyfile(SITE / name, folder / name)
    payloads.write(folder / DATA)


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        del format, args


@contextmanager
def serve(folder: Path) -> Iterator[str]:
    """Serve `folder` on a free port of 127.0.0.1; yields the origin, ending in a slash."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(_Quiet, directory=str(folder)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@dataclass
class Opened:
    """A loaded page, what went wrong while it loaded, and every request sent elsewhere."""

    page: Page
    origin: str
    problems: list[str] = field(default_factory=list)
    outside: list[str] = field(default_factory=list)


def _watch(opened: Opened) -> None:
    def on_console(message: ConsoleMessage) -> None:
        if message.type == "error":
            opened.problems.append(f"console error: {message.text}")

    def on_response(response: Response) -> None:
        if response.status >= HTTPStatus.BAD_REQUEST:
            opened.problems.append(f"HTTP {response.status}: {response.url}")

    def on_route(route: Route) -> None:
        if route.request.url.startswith(opened.origin):
            route.continue_()
        else:
            opened.outside.append(route.request.url)
            route.abort()

    opened.page.on("console", on_console)
    opened.page.on("pageerror", lambda error: opened.problems.append(f"page error: {error}"))
    opened.page.on("response", on_response)
    opened.page.route("**/*", on_route)


def open_page(context: BrowserContext, origin: str) -> Opened:
    """The page at `origin`, reading `data/`, once its content is shown."""
    opened = Opened(context.new_page(), origin)
    _watch(opened)
    opened.page.goto(f"{origin}index.html?data=/{DATA}/")
    opened.page.wait_for_selector("#content", state="visible", timeout=LOAD_TIMEOUT_MS)
    return opened


Opener = Callable[[int], Opened]


@contextmanager
def opener(browser: Browser, origin: str) -> Iterator[Opener]:
    """Opens the page at a viewport width; closes every context it made."""
    contexts: list[BrowserContext] = []

    def open_at(width: int) -> Opened:
        context = browser.new_context(viewport={"width": width, "height": HEIGHT})
        contexts.append(context)
        return open_page(context, origin)

    try:
        yield open_at
    finally:
        for context in contexts:
            context.close()


def overflow(page: Page) -> tuple[int, int]:
    """The document's scroll width and client width; no horizontal scroll when the first is
    at most the second."""
    widths: list[int] = page.evaluate(
        "() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]"
    )
    return widths[0], widths[1]


def box_widths(page: Page) -> dict[str, tuple[int, int]]:
    """Each shown `.scroll` box's scroll width and client width, by the id of the heading that
    names it; its table fits the box when the first is at most the second (#287, D-099)."""
    boxes: list[list[Any]] = page.evaluate(
        """() => [...document.querySelectorAll(".scroll")]
          .filter((box) => box.checkVisibility())
          .map((box) => [box.getAttribute("aria-labelledby"), box.scrollWidth, box.clientWidth])"""
    )
    return {name: (scroll_width, client_width) for name, scroll_width, client_width in boxes}


def scan(page: Page) -> dict[str, Any]:
    """axe-core's results on the WCAG A and AA rules: violations, incomplete, passes."""
    response: dict[str, Any] = Axe().run(page, options=AXE_OPTIONS).response
    return response


def violations(response: dict[str, Any]) -> list[str]:
    """Each violation as its rule, impact and the elements it found."""
    return [
        f"{v['id']} ({v['impact']}): {[n['target'] for n in v['nodes']]}"
        for v in response["violations"]
    ]


def keep(name: str, page: Page, report: dict[str, Any] | None = None) -> None:
    """Save the page's full screenshot, and axe's report if given, for CI's artifact."""
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=ARTIFACTS / f"{name}.png", full_page=True)
    if report is not None:
        summary = {k: report[k] for k in ("violations", "incomplete", "testEngine", "url")}
        summary["passes"] = sorted(p["id"] for p in report["passes"])
        text = json.dumps(summary, indent=2, sort_keys=True) + "\n"
        (ARTIFACTS / f"{name}.axe.json").write_text(text, encoding="utf-8")

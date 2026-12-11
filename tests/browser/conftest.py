"""One headless Chromium and one local origin per module; a page per test (#280, D-098)."""

from collections.abc import Iterator

import pytest
from playwright.sync_api import Browser, sync_playwright

from tests.browser.page import Opener, opener, serve, stage


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        chromium = playwright.chromium.launch()
        yield chromium
        chromium.close()


@pytest.fixture(scope="module")
def origin(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    folder = tmp_path_factory.mktemp("pages")
    stage(folder)
    with serve(folder) as url:
        yield url


@pytest.fixture
def open_at(browser: Browser, origin: str) -> Iterator[Opener]:
    with opener(browser, origin) as open_page_at:
        yield open_page_at

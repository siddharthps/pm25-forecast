"""A test that loads torch must carry the `lstm` marker (T20, D-075; the TCN's too, D-076),
one that loads Evidently the `evidently` marker (#232, D-086), and one that loads Playwright
the `browser` marker (#280, D-098).

torch costs about 4.6 s to import, and every test worker that loads it pays that, so the
LSTM's and the TCN's tests run outside the core suite, in their own CI job, as MLflow's do
(D-068). Evidently costs about 5 s to import, so its tests do the same. A test
without the marker that loads its module fails, saying why, so none slips back into the core suite.
Each phase is checked, so torch loaded by a fixture's setup or teardown fails it too (#195).
Each is judged against the state before the test's setup: torch already there then (mutmut runs
every test in one process) and set aside and put back is not a load (#206). A load is reported
once, at the phase that made it.
"""

import sys
from collections.abc import Generator

import pytest

GUARDED = "torch"
MARKER = "lstm"
GUARDS = (
    (GUARDED, MARKER, "D-075", "the LSTM's and the TCN's tests (torch, worker processes)"),
    ("evidently", "evidently", "D-086", "the drift report's tests (Evidently)"),
    ("playwright", "browser", "D-098", "the page's check in headless Chromium (Playwright, axe)"),
)
ACCOUNTED = {module: pytest.StashKey[bool]() for module, *_ in GUARDS}


def pytest_configure(config: pytest.Config) -> None:
    for _module, marker, decision, what in GUARDS:
        config.addinivalue_line("markers", f"{marker}: {what}; own CI job ({decision})")


def _guarded(item: pytest.Item) -> Generator[None, object, object]:
    accounted = {m: item.stash.setdefault(ACCOUNTED[m], m in sys.modules) for m, *_ in GUARDS}
    result = yield
    for module, marker, decision, _what in GUARDS:
        loaded = not accounted[module] and module in sys.modules
        if loaded and item.get_closest_marker(marker) is None:
            item.stash[ACCOUNTED[module]] = True
            pytest.fail(
                f"{item.nodeid} loaded {module}: mark it {marker} ({decision})", pytrace=False
            )
    return result


@pytest.hookimpl(wrapper=True)
def pytest_runtest_setup(item: pytest.Item) -> Generator[None, object, object]:
    return (yield from _guarded(item))


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item: pytest.Item) -> Generator[None, object, object]:
    return (yield from _guarded(item))


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item: pytest.Item) -> Generator[None, object, object]:
    return (yield from _guarded(item))

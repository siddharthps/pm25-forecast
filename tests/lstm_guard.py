"""A test that loads torch must carry the `lstm` marker (T20, D-075; the TCN's too, D-076).

torch costs about 4.6 s to import, and every test worker that loads it pays that, so the
LSTM's and the TCN's tests run outside the core suite, in their own CI job, as MLflow's do
(D-068). A test
without the marker that loads torch fails, saying why, so none slips back into the core suite.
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
ACCOUNTED = pytest.StashKey[bool]()


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        f"{MARKER}: the LSTM's and the TCN's tests (torch, worker processes); own CI job (D-075)",
    )


def _guarded(item: pytest.Item) -> Generator[None, object, object]:
    accounted = item.stash.setdefault(ACCOUNTED, GUARDED in sys.modules)
    result = yield
    if not accounted and GUARDED in sys.modules and item.get_closest_marker(MARKER) is None:
        item.stash[ACCOUNTED] = True
        pytest.fail(f"{item.nodeid} loaded {GUARDED}: mark it {MARKER} (D-075)", pytrace=False)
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

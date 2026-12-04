"""A test that loads torch without the `lstm` marker fails (T20, D-075).

The plugin runs here inside a small inner pytest session. The inner tests put a stand-in module
named torch in `sys.modules`, so the real one (4.6 s) never loads in the core suite.
"""

import sys
from collections.abc import Iterator

import pytest

from tests.lstm_guard import GUARDED

LOADS = (
    "import sys, types\n\n"
    "{mark}def test_loads():\n"
    "    sys.modules['torch'] = types.ModuleType('torch')\n"
)


@pytest.fixture
def no_torch(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The real torch, if an `lstm` test loaded it in this process (mutmut runs every test in
    one), is set aside and put back afterwards; the stand-in is removed."""
    monkeypatch.delitem(sys.modules, GUARDED, raising=False)
    yield
    sys.modules.pop(GUARDED, None)


def _run(pytester: pytest.Pytester, mark: str) -> pytest.RunResult:
    pytester.makepyfile(LOADS.format(mark=mark))
    return pytester.runpytest_inprocess("-p", "tests.lstm_guard", "-p", "no:cacheprovider")


@pytest.mark.usefixtures("no_torch")
def test_an_unmarked_test_that_loads_torch_fails_and_says_why(pytester: pytest.Pytester) -> None:
    result = _run(pytester, "")
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    result.stdout.fnmatch_lines(["*test_loads loaded torch: mark it lstm (D-075)*"])


@pytest.mark.usefixtures("no_torch")
def test_a_marked_test_may_load_torch(pytester: pytest.Pytester) -> None:
    assert _run(pytester, "import pytest\n\n@pytest.mark.lstm\n").ret == pytest.ExitCode.OK

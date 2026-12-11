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


IN_FIXTURE = (
    "import sys, types\n\n"
    "import pytest\n\n\n"
    "@pytest.fixture\n"
    "def model():\n"
    "{before}"
    "    yield\n"
    "{after}\n\n"
    "{mark}def test_uses(model):\n"
    "    pass\n"
)
LOAD = "    sys.modules['torch'] = types.ModuleType('torch')\n"


def _run_fixture(pytester: pytest.Pytester, *, setup: bool, mark: str = "") -> pytest.RunResult:
    before, after = (LOAD, "") if setup else ("", LOAD)
    pytester.makepyfile(IN_FIXTURE.format(before=before, after=after, mark=mark))
    return pytester.runpytest_inprocess("-p", "tests.lstm_guard", "-p", "no:cacheprovider")


@pytest.mark.usefixtures("no_torch")
@pytest.mark.parametrize(("setup", "phase"), [(True, "setup"), (False, "teardown")])
def test_torch_loaded_by_a_fixture_fails_the_unmarked_test(
    pytester: pytest.Pytester, setup: bool, phase: str
) -> None:
    """#195: the call phase alone missed a fixture's import, before or after the test."""
    result = _run_fixture(pytester, setup=setup)
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    result.assert_outcomes(passed=0 if setup else 1, errors=1)
    result.stdout.fnmatch_lines(
        [f"*ERROR at {phase} of test_uses*", "*test_uses loaded torch: mark it lstm (D-075)*"]
    )


@pytest.mark.usefixtures("no_torch")
@pytest.mark.parametrize("setup", [True, False])
def test_a_marked_test_may_load_torch_in_a_fixture(pytester: pytest.Pytester, setup: bool) -> None:
    result = _run_fixture(pytester, setup=setup, mark="@pytest.mark.lstm\n")
    assert result.ret == pytest.ExitCode.OK


SET_ASIDE = (
    "import sys, types\n\n"
    "import pytest\n\n\n"
    "@pytest.mark.lstm\n"
    "def test_a_loads():\n"
    "    sys.modules['torch'] = types.ModuleType('torch')\n\n\n"
    "@pytest.fixture\n"
    "def no_torch(monkeypatch):\n"
    "    monkeypatch.delitem(sys.modules, 'torch')\n"
    "    yield\n\n\n"
    "def test_b_sets_it_aside(no_torch):\n"
    "    assert 'torch' not in sys.modules\n"
)


@pytest.mark.usefixtures("no_torch")
def test_torch_put_back_at_teardown_is_not_a_load(pytester: pytest.Pytester) -> None:
    """#206: mutmut runs every test in one process, so torch is often there before a test;
    setting it aside and putting it back is not loading it."""
    pytester.makepyfile(SET_ASIDE)
    result = pytester.runpytest_inprocess("-p", "tests.lstm_guard", "-p", "no:cacheprovider")
    result.assert_outcomes(passed=2)


@pytest.fixture
def no_evidently(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """As `no_torch`, for Evidently (#232)."""
    monkeypatch.delitem(sys.modules, "evidently", raising=False)
    yield
    sys.modules.pop("evidently", None)


LOADS_EVIDENTLY = (
    "import sys, types\n\n"
    "{mark}def test_loads():\n"
    "    sys.modules['evidently'] = types.ModuleType('evidently')\n"
)


@pytest.mark.usefixtures("no_evidently", "no_torch")
@pytest.mark.parametrize(
    ("mark", "outcome"),
    [("", pytest.ExitCode.TESTS_FAILED), ("@pytest.mark.evidently\n", pytest.ExitCode.OK)],
)
def test_a_test_that_loads_evidently_needs_its_marker(
    pytester: pytest.Pytester, mark: str, outcome: pytest.ExitCode
) -> None:
    pytester.makepyfile(LOADS_EVIDENTLY.format(mark=f"import pytest\n\n{mark}" if mark else ""))
    result = pytester.runpytest_inprocess("-p", "tests.lstm_guard", "-p", "no:cacheprovider")
    assert result.ret == outcome
    if outcome == pytest.ExitCode.TESTS_FAILED:
        result.stdout.fnmatch_lines(["*test_loads loaded evidently: mark it evidently (D-086)*"])


@pytest.fixture
def no_playwright(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """As `no_torch`, for Playwright (#280)."""
    monkeypatch.delitem(sys.modules, "playwright", raising=False)
    yield
    sys.modules.pop("playwright", None)


@pytest.mark.usefixtures("no_playwright", "no_evidently", "no_torch")
@pytest.mark.parametrize(
    ("mark", "outcome"),
    [
        ("", pytest.ExitCode.TESTS_FAILED),
        ("@pytest.mark.lstm\n", pytest.ExitCode.TESTS_FAILED),
        ("@pytest.mark.browser\n", pytest.ExitCode.OK),
    ],
)
def test_a_test_that_loads_playwright_needs_the_browser_marker(
    pytester: pytest.Pytester, mark: str, outcome: pytest.ExitCode
) -> None:
    pytester.makepyfile(
        "import sys, types\n\nimport pytest\n\n"
        f"{mark}def test_loads():\n"
        "    sys.modules['playwright'] = types.ModuleType('playwright')\n"
    )
    result = pytester.runpytest_inprocess("-p", "tests.lstm_guard", "-p", "no:cacheprovider")
    assert result.ret == outcome
    if outcome == pytest.ExitCode.TESTS_FAILED:
        result.stdout.fnmatch_lines(["*test_loads loaded playwright: mark it browser (D-098)*"])


@pytest.mark.usefixtures("no_evidently", "no_torch")
def test_the_lstm_marker_doesnt_excuse_loading_evidently(pytester: pytest.Pytester) -> None:
    pytester.makepyfile(LOADS_EVIDENTLY.format(mark="import pytest\n\n@pytest.mark.lstm\n"))
    result = pytester.runpytest_inprocess("-p", "tests.lstm_guard", "-p", "no:cacheprovider")
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    result.stdout.fnmatch_lines(["*loaded evidently: mark it evidently (D-086)*"])

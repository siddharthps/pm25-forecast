"""The suite's time limit (#83, D-046, #163): a run slower than its calibrated limit fails.

The limit is `SUITE_BUDGET_UNITS` times the time a fixed piece of work (the probe) takes on the
same machine, so a slow CI runner gets a longer limit in seconds and a fast one a shorter one.
Unset, as on the owner's PC, nothing is timed and the probe doesn't run. The plugin runs here
inside a small inner pytest session, with the probe's time replaced by a fixed one.
"""

import pytest

import tests.suite_budget as budget
from tests.repo_config import ROOT, steps, workflow
from tests.suite_budget import ENV

SLOW = "import time\n\ndef test_slow():\n    time.sleep(0.2)\n"
FAILING = "import time\n\ndef test_slow_and_wrong():\n    time.sleep(0.2)\n    assert False\n"


def _run(pytester: pytest.Pytester, body: str) -> pytest.RunResult:
    pytester.makepyfile(body)
    return pytester.runpytest_inprocess("-p", "tests.suite_budget", "-p", "no:cacheprovider")


def _probe_takes(monkeypatch: pytest.MonkeyPatch, seconds: float) -> None:
    monkeypatch.setattr(budget, "probe_seconds", lambda: seconds)


def _probe_must_not_run(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail() -> float:
        raise AssertionError("the probe ran without a budget")

    monkeypatch.setattr(budget, "probe_seconds", fail)


def test_without_a_budget_nothing_is_timed_and_the_probe_never_runs(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(ENV, raising=False)
    _probe_must_not_run(monkeypatch)
    result = _run(pytester, SLOW)
    assert result.ret == pytest.ExitCode.OK
    assert "SUITE_BUDGET_UNITS" not in result.stdout.str()


def test_a_run_within_its_limit_passes_and_reports_the_numbers(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(ENV, "60")
    _probe_takes(monkeypatch, 0.01)
    result = _run(pytester, SLOW)
    assert result.ret == pytest.ExitCode.OK
    result.stdout.fnmatch_lines(["*limit 0.6 s (60 units * probe 0.0100 s; SUITE_BUDGET_UNITS*"])


def test_a_run_over_its_limit_fails_and_says_why(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(ENV, "5")
    _probe_takes(monkeypatch, 0.01)
    result = _run(pytester, SLOW)
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    result.stdout.fnmatch_lines(
        ["FAILED: the run took 0.2* s, over its limit of 0.05 s (5 units * probe 0.0100 s*"]
    )


def test_the_same_units_give_a_slower_machine_a_longer_limit(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run that fails above, with a probe ten times slower (a slower CPU), passes."""
    monkeypatch.setenv(ENV, "5")
    _probe_takes(monkeypatch, 0.1)
    assert _run(pytester, SLOW).ret == pytest.ExitCode.OK


def test_being_over_the_limit_never_hides_a_failure(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(ENV, "5")
    _probe_takes(monkeypatch, 0.01)
    result = _run(pytester, FAILING)
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    result.assert_outcomes(failed=1)


@pytest.mark.parametrize("raw", ["", "fast", "0", "-5", "nan", "inf"])
def test_a_bad_budget_is_a_usage_error_before_the_probe_runs(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, raw: str
) -> None:
    monkeypatch.setenv(ENV, raw)
    _probe_must_not_run(monkeypatch)
    result = _run(pytester, SLOW)
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines([f"*{ENV} must be a positive number*"])


def test_the_probe_is_the_fastest_of_its_repeats(monkeypatch: pytest.MonkeyPatch) -> None:
    ticks = iter([0.0, 3.0, 10.0, 11.0, 20.0, 22.0])
    monkeypatch.setattr(budget, "REPEATS", 3)
    monkeypatch.setattr(budget, "work", lambda: (0, 0))
    assert budget.probe_seconds(clock=lambda: next(ticks)) == 1.0


def test_the_probe_does_a_fixed_amount_of_work() -> None:
    """Changing the probe's work changes what a unit means: that needs a new D-entry and a
    re-measured `SUITE_BUDGET_UNITS`, so the work is pinned by its result."""
    assert budget.work() == budget.WORK_CHECKSUM == PINNED_CHECKSUM


PINNED_CHECKSUM = (200, 149_262_998)


def test_ci_runs_the_core_suite_with_the_calibrated_budget() -> None:
    core = [s for s in steps(workflow("ci.yml")) if s.get("name") == "Core tests with coverage"]
    assert len(core) == 1
    env = core[0].get("env", {})
    assert env == {ENV: CI_UNITS}


CI_UNITS = "0"


def test_the_old_seconds_limit_is_gone_everywhere() -> None:
    """One rule: the fixed 75 s `SUITE_BUDGET_S` was retired by #163."""
    for path in [ROOT / ".github" / "workflows" / "ci.yml", ROOT / "DEVELOPMENT.md"]:
        assert "SUITE_BUDGET_S" not in path.read_text(encoding="utf-8"), path.name


def test_the_plugin_is_loaded_for_every_run() -> None:
    conftest = (ROOT / "tests" / "conftest.py").read_text(encoding="utf-8")
    assert '"tests.suite_budget"' in conftest

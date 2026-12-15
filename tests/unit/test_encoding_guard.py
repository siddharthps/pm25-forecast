"""The encoding guard (#322, D-108): every test run has PEP 597's flag on, so a text open
without an encoding raises `EncodingWarning`, which the suite's `error` filter makes a failure.

Linux reads and writes UTF-8 by default and this PC cp1252, so without the flag a missing
`encoding=` passes on Linux (CI, mutmut) and misreads `µg/m³` on Windows. Python reads the
flag only at start, so a run without it stops before any test (`tests.encoding_guard`). The
plugin's refusal is checked in a fresh interpreter started without the variable.
"""

import re
import sys
import warnings
from pathlib import Path

import pytest

from tests.encoding_guard import ENV
from tests.repo_config import ROOT, workflow

COMMAND_DOCS = [
    ROOT / "DEVELOPMENT.md",
    ROOT / "notes" / "SPEC.md",
    ROOT / ".claude" / "skills" / "delete-comment" / "SKILL.md",
]
RUNS_PYTEST = re.compile(r"uv run (pytest|mutmut run)\b")


def test_this_run_has_the_flag_on() -> None:
    assert sys.flags.warn_default_encoding == 1


def test_a_run_without_the_flag_stops_before_any_test_and_says_why(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(ENV, raising=False)
    monkeypatch.setenv("PYTHONPATH", str(ROOT))
    pytester.makepyfile("def test_never_reached():\n    raise AssertionError\n")
    result = pytester.runpytest_subprocess("-p", "tests.encoding_guard", "-p", "no:cacheprovider")
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines([f"*{ENV}=1 is not set*DEVELOPMENT.md*"])
    assert "test_never_reached" not in result.stdout.str()


def test_an_open_without_an_encoding_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(EncodingWarning, match="'encoding' argument not specified"):
        (tmp_path / "page.md").write_text("µg/m³")


def test_an_encoding_warning_is_never_ignored_for_our_code() -> None:
    for filt in warnings.filters:
        action, _message, category, module, _ = filt
        if action == "ignore" and issubclass(EncodingWarning, category):
            assert module is not None, f"an EncodingWarning ignore names no module: {filt}"
            for ours in ("airwatch.forecast.run", "tests.unit.test_x", "scripts.aqs_bulk"):
                assert not module.match(ours), f"{module.pattern!r} would hide {ours}"


def test_the_plugin_is_loaded_for_every_run() -> None:
    conftest = (ROOT / "tests" / "conftest.py").read_text(encoding="utf-8")
    assert '"tests.encoding_guard"' in conftest


@pytest.mark.parametrize("name", ["ci.yml", "mutmut.yml"])
def test_every_job_running_pytest_or_mutmut_sets_the_flag(name: str) -> None:
    jobs = workflow(name)["jobs"]
    testing = {
        job_id: job
        for job_id, job in jobs.items()
        if any(re.search(r"\b(pytest|mutmut run)\b", str(s.get("run", ""))) for s in job["steps"])
    }
    assert testing, f"guards the guard: {name} must have a job running pytest or mutmut"
    for job_id, job in testing.items():
        assert job.get("env", {}).get(ENV) == "1", f"{name}: job {job_id} must set {ENV}: '1'"


@pytest.mark.parametrize("path", COMMAND_DOCS, ids=lambda p: p.name)
def test_every_documented_command_running_pytest_sets_the_flag(path: Path) -> None:
    """`mutmut run` starts pytest too. A line passes with the flag before its command, or after
    an `export` of it earlier in the same code block."""
    checked, exported = 0, False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.lstrip().startswith("```"):
            exported = False
        elif line.strip() == f"export {ENV}=1":
            exported = True
        elif RUNS_PYTEST.search(line):
            checked += 1
            prefixed = re.match(rf"\s*(\S+=\S+ )*{ENV}=1 uv run (pytest|mutmut run)\b", line)
            assert exported or prefixed, line
    assert checked, f"guards the guard: {path.name} must give a command that runs pytest"

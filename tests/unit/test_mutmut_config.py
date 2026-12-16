"""mutmut runs the core suite in a copy of the repo, so the copy must hold all of it (#42).

The repo-wide tests read files outside `src/` and `tests/` (the page, the workflows, the docs).
A top-level entry missing from `also_copy` breaks mutmut's clean run, and every mutant is left
"not checked".
"""

import ast
import subprocess
import tomllib
from pathlib import Path
from typing import Any

import pytest
from mutmut.configuration import get_mutants_dir

from tests.repo_config import load_yaml, run_lines, steps, triggers
from tests.unit import test_lint_config
from tests.unit.devtools import test_comments

ROOT = Path(__file__).resolve().parents[2]


def _mutmut() -> dict[str, list[str]]:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    config: dict[str, list[str]] = pyproject["tool"]["mutmut"]
    return config


def test_every_tracked_top_level_entry_is_copied() -> None:
    tracked = subprocess.run(
        ["git", "ls-tree", "--name-only", "HEAD"],  # noqa: S607  (git from PATH, fixed arguments)
        cwd=ROOT,
        capture_output=True,
        encoding="utf-8",
        check=True,
    ).stdout.split()
    assert "src" in tracked
    copied = {entry.rstrip("/") for entry in _mutmut()["also_copy"]}
    assert set(tracked) - {"src"} <= copied


def test_it_mutates_only_listed_source_files() -> None:
    config = _mutmut()
    assert config["source_paths"] == ["src/"]
    for path in config["only_mutate"]:
        assert (ROOT / path).is_file(), path


def _mutants_dir(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.chdir(ROOT)
    return get_mutants_dir().as_posix()


def test_the_scope_tests_skip_exactly_mutmuts_copy(monkeypatch: pytest.MonkeyPatch) -> None:
    """#342: the disk-walking scope tests skip mutmut's copy of the repo by the name mutmut
    itself writes to, so a renamed `mutants_dir` can't leave a stale skip behind."""
    copy = _mutants_dir(monkeypatch)
    assert test_comments.MUTMUT_COPY == test_lint_config.MUTMUT_COPY == copy


def test_mutmuts_copy_is_gitignored(monkeypatch: pytest.MonkeyPatch) -> None:
    """#342: the scope tests' skip may only ever cover generated files, never code of ours."""
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert f"{_mutants_dir(monkeypatch)}/" in gitignore


def _not_mutated() -> dict[str, str]:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    table: dict[str, str] = pyproject["tool"]["airwatch"]["not_mutated"]
    return table


def _modules() -> set[str]:
    return {
        path.relative_to(ROOT).as_posix()
        for path in (ROOT / "src").rglob("*.py")
        if path.name != "__init__.py"
    }


def test_every_source_module_is_mutated_or_left_out_with_a_reason() -> None:
    """D-107: a module no decision placed fails here, as the 21 unplaced before #317 would."""
    listed, left_out = set(_mutmut()["only_mutate"]), set(_not_mutated())
    assert not listed & left_out
    assert sorted(_modules() - listed - left_out) == []
    assert sorted(left_out - _modules()) == []


def test_each_module_left_out_names_its_reason() -> None:
    for path, reason in _not_mutated().items():
        assert len(reason.split()) >= 3, path


def test_package_files_hold_no_function_or_class() -> None:
    """The fence skips `__init__.py`; a function or class there would escape it."""
    for path in (ROOT / "src").rglob("__init__.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        defs = [n for n in tree.body if isinstance(n, ast.FunctionDef | ast.ClassDef)]
        assert defs == [], path


OPT_IN = {"live", "browser"}
"""Test folders mutmut may skip: `live` calls real external APIs (never in CI); `browser` needs
headless Chromium, which mutmut's runner doesn't install, and checks `site/`, not a mutated
module (D-098)."""


def test_mutmut_runs_every_offline_test_folder() -> None:
    """#112: with `tests/integration` left out, every mutant only the integration tests catch
    (the forecast's publish path, the job) was reported as a survivor: 88 in `run_daily` alone."""
    folders = {
        p.name
        for p in (ROOT / "tests").iterdir()
        if p.is_dir() and any(p.rglob("test_*.py")) and p.name not in OPT_IN
    }
    assert folders == {"unit", "property", "integration"}, "a new test folder: add it here"
    selection = set(_mutmut()["pytest_add_cli_args_test_selection"])
    assert {f"tests/{f}" for f in folders} <= selection


def test_mutmut_runs_the_mlflow_tests_too() -> None:
    """D-068: the core suite leaves `-m mlflow` out, but `training/tracking.py` is mutated, so
    mutmut's own `-m` (it comes after addopts, so it wins) must keep them."""
    args = _mutmut()["pytest_add_cli_args"]
    assert args[args.index("-m") + 1] == "not slow and not live"


MUTMUT_WORKFLOW = ROOT / ".github" / "workflows" / "mutmut.yml"
TIME_LIMIT = "${{ inputs.modules == '' && 360 || 90 }}"
"""Owner's choice (#248): 90 min for chosen modules (about 3 times the longest seen, 32 min),
360 for the whole list (GitHub's cap; never timed yet). A blank choice is refused, not run."""


def _workflow() -> dict[Any, Any]:
    return load_yaml(MUTMUT_WORKFLOW)


def test_a_dispatch_names_the_modules_and_empty_means_the_whole_list() -> None:
    modules = triggers(_workflow())["workflow_dispatch"]["inputs"]["modules"]
    assert modules["type"] == "string"
    assert modules["required"] is False
    assert modules["default"] == ""


def test_the_choice_reaches_the_job_only_through_an_environment_variable() -> None:
    """Pasted into a `run:` line, `${{ inputs.modules }}` would run as shell code."""
    (job,) = _workflow()["jobs"].values()
    assert job["env"] == {
        "MUTMUT_MODULES": "${{ inputs.modules }}",
        "PYTHONWARNDEFAULTENCODING": "1",
    }
    assert "${{" not in run_lines(_workflow())


def test_the_choice_is_checked_before_mutmut_starts_and_passed_as_patterns() -> None:
    runs = [str(step.get("run", "")) for step in steps(_workflow())]
    choose = next(i for i, r in enumerate(runs) if "airwatch.devtools.mutmut_select patterns" in r)
    run = next(i for i, r in enumerate(runs) if "uv run mutmut run" in r)
    assert choose < run
    assert '"${patterns[@]}"' in runs[run]


def test_the_job_never_rewrites_pyproject() -> None:
    runs = run_lines(_workflow())
    assert "pyproject" not in runs
    assert "only_mutate" not in runs


def test_runs_wait_in_line_one_at_a_time_repo_wide() -> None:
    """Owner's choice (#248): no run cancels another; up to 100 wait, first in first out."""
    assert _workflow()["concurrency"] == {
        "group": "mutmut",
        "cancel-in-progress": False,
        "queue": "max",
    }


def test_the_time_limit_is_the_one_decided() -> None:
    (job,) = _workflow()["jobs"].values()
    assert job["timeout-minutes"] == TIME_LIMIT


def test_the_summary_names_the_modules_the_minutes_and_only_their_survivors() -> None:
    (report,) = [s for s in steps(_workflow()) if "GITHUB_STEP_SUMMARY" in str(s.get("run", ""))]
    assert report["if"] == "always()"
    text = str(report["run"])
    assert "airwatch.devtools.mutmut_select describe" in text
    assert "Minutes" in text
    filtered = "uv run mutmut results | uv run python -m airwatch.devtools.mutmut_select filter"
    assert f"{filtered} | tee /dev/stderr" in text, "the log keeps it too: no API reads a summary"

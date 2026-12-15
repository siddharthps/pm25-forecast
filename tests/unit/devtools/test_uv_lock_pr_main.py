"""The weekly lock job's last step, as the workflow runs it (#335): `uv_lock_pr.main()`.

- A failed step exits 1 with one line on stderr naming it, prints nothing to stdout and adds
  nothing to the step summary, so the workflow run fails visibly.
- Otherwise it exits 0, prints the outcome's line and appends it to `GITHUB_STEP_SUMMARY` when
  that is set (keeping what is there), and to no file when it isn't.
- `open_pr` is handed the real runner and the `APP_SLUG` from the environment, or "" without it.

`open_pr` is swapped for a recorder; no command runs.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from airwatch.devtools import uv_lock_pr
from airwatch.devtools.uv_lock_pr import SUMMARY, StepFailedError

SLUG = "pm25-lock-bot"


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> Callable[[str | Exception], list[tuple[Any, str]]]:
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setenv("APP_SLUG", SLUG)

    def install(outcome: str | Exception) -> list[tuple[Any, str]]:
        calls: list[tuple[Any, str]] = []

        def open_pr(run: Any, app_slug: str) -> str:
            calls.append((run, app_slug))
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        monkeypatch.setattr(uv_lock_pr, "open_pr", open_pr)
        return calls

    return install


def test_a_failed_step_exits_1_and_says_which(
    opened: Callable[..., list[tuple[Any, str]]],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    opened(StepFailedError("push failed (exit 128)"))
    assert uv_lock_pr.main() == 1
    out = capsys.readouterr()
    assert out.err == "uv-lock PR: push failed (exit 128)\n"
    assert out.out == ""
    assert not summary.exists()


@pytest.mark.parametrize("outcome", ["unchanged", "created", "updated"])
def test_a_run_exits_0_and_prints_its_line(
    opened: Callable[..., list[tuple[Any, str]]],
    capsys: pytest.CaptureFixture[str],
    outcome: str,
) -> None:
    calls = opened(outcome)
    assert uv_lock_pr.main() == 0
    assert capsys.readouterr().out == SUMMARY[outcome] + "\n"
    assert calls == [(uv_lock_pr._real_run, SLUG)]


def test_the_line_is_appended_to_the_step_summary(
    opened: Callable[..., list[tuple[Any, str]]],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    summary = tmp_path / "summary.md"
    summary.write_bytes(b"## Earlier step\n")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    opened("created")
    uv_lock_pr.main()
    assert summary.read_text(encoding="utf-8") == f"## Earlier step\n{SUMMARY['created']}\n"


def test_without_a_step_summary_no_file_is_written(
    opened: Callable[..., list[tuple[Any, str]]],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    opened("created")
    uv_lock_pr.main()
    assert list(tmp_path.iterdir()) == []


def test_without_an_app_slug_open_pr_gets_an_empty_one(
    opened: Callable[..., list[tuple[Any, str]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = opened("unchanged")
    monkeypatch.delenv("APP_SLUG")
    uv_lock_pr.main()
    assert calls == [(uv_lock_pr._real_run, "")]

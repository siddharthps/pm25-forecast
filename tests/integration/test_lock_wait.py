"""The weekly lock job's output passes CI's lock check (#150, D-063).

On 2026-11-30 the job's `uv lock --upgrade --exclude-newer "7 days"` wrote the wait into
`uv.lock` (`exclude-newer-span = "P7D"`), and CI's plain `uv lock --check` then saw the setting
as removed and failed every lock PR. This runs both commands exactly as the two workflows spell
them, with the pinned uv, on a dependency-free project carrying the real `[tool.uv]` table, so
it's offline and takes about a second. A local plain `uv lock` must leave the job's lock alone too.
"""

import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

from tests.repo_config import ROOT, WORKFLOWS, load_yaml, steps

PYPROJECT = (ROOT / "pyproject.toml").read_text(encoding="utf-8")


def _uv_lock_run(workflow: str, prefix: str) -> list[str]:
    runs = [str(s.get("run", "")).strip() for s in steps(load_yaml(WORKFLOWS / workflow))]
    (found,) = [r for r in runs if r.startswith(prefix)]
    return shlex.split(found)


def _tool_uv_table() -> str:
    match = re.search(r"^\[tool\.uv\]\n(?:(?!\[)[^\n]*\n)*", PYPROJECT, flags=re.MULTILINE)
    assert match, "pyproject.toml has a [tool.uv] table"
    return match.group(0)


def _uv(args: list[str], project: Path) -> subprocess.CompletedProcess[str]:
    uv = shutil.which("uv")
    assert uv, "uv must be on PATH"
    assert args[:2] == ["uv", "lock"], args
    env = {**os.environ, "UV_OFFLINE": "1", "UV_NO_CONFIG": "1"}
    return subprocess.run(
        [uv, *args[1:]], cwd=project, env=env, capture_output=True, encoding="utf-8", check=False
    )


def test_the_jobs_lock_passes_cis_check_and_a_local_lock(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "fixture"\nversion = "0"\nrequires-python = ">=3.12"\n\n'
        + _tool_uv_table(),
        encoding="utf-8",
    )
    job = _uv_lock_run("uv-lock-upgrade.yml", "uv lock")
    check = _uv_lock_run("ci.yml", "uv lock --check")

    locked = _uv(job, tmp_path)
    assert locked.returncode == 0, locked.stderr
    lock = (tmp_path / "uv.lock").read_text(encoding="utf-8")

    checked = _uv(check, tmp_path)
    assert checked.returncode == 0, checked.stderr

    local = _uv(["uv", "lock"], tmp_path)
    assert local.returncode == 0, local.stderr
    assert (tmp_path / "uv.lock").read_text(encoding="utf-8") == lock, (
        "a local `uv lock` rewrote the job's lock"
    )

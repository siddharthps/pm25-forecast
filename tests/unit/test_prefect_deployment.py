"""The Prefect deployments' rules, read from prefect.yaml (#15, T8; D-011, D-019, D-040, D-088).

The daily schedule is the frozen issue time; the weekly drift run is Monday after it and done
before the watchdog's 08:00 check; a scheduled run publishes and a manual one doesn't; each run
installs exactly what uv.lock says, the drift run its own file; no secret is in the file; at
most 5 deployments.
"""

import re
from datetime import timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from airwatch.timeutil import ISSUE_HOUR_LOCAL, ISSUE_TZ
from tests.repo_config import DRIFT_EXPORT, PREFECT_EXPORT, ROOT, load_yaml, uv_export

PREFECT_YAML = ROOT / "prefect.yaml"
REQUIREMENTS = ROOT / "requirements" / "prefect-run.txt"
DRIFT_REQUIREMENTS = ROOT / "requirements" / "prefect-drift.txt"
DEPLOYMENTS = ("daily-forecast", "weekly-drift")
WATCHDOG_CHECK_HOUR = 8
INDEXES = [
    "--index-url",
    "https://pypi.org/simple",
    "--extra-index-url",
    "https://download.pytorch.org/whl/cpu",
]
HOBBY_DEPLOYMENTS = 5


def _config() -> dict[str, Any]:
    return load_yaml(PREFECT_YAML)


def _deployment(name: str) -> dict[str, Any]:
    found = [d for d in _config()["deployments"] if d["name"] == name]
    assert len(found) == 1
    deployment: dict[str, Any] = found[0]
    return deployment


def _daily() -> dict[str, Any]:
    return _deployment("daily-forecast")


def _drift() -> dict[str, Any]:
    return _deployment("weekly-drift")


def _env(name: str = "daily-forecast") -> dict[str, str]:
    env: dict[str, str] = _deployment(name)["work_pool"]["job_variables"]["env"]
    return env


def _steps(name: str, pull: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    found = pull if pull is not None else _config()["pull"]
    return [step[name] for step in found if name in step]


def _pins(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    return dict(re.findall(r"^([A-Za-z0-9_.-]+)==(\S+)", text, flags=re.MULTILINE))


def test_deployments_stay_within_the_hobby_plan() -> None:
    assert 1 <= len(_config()["deployments"]) <= HOBBY_DEPLOYMENTS
    assert sorted(d["name"] for d in _config()["deployments"]) == sorted(DEPLOYMENTS)


def test_the_schedule_is_the_frozen_issue_time() -> None:
    schedules = _daily()["schedules"]
    assert len(schedules) == 1
    assert schedules[0]["cron"] == f"0 {ISSUE_HOUR_LOCAL} * * *"
    assert schedules[0]["timezone"] == str(ISSUE_TZ)
    assert schedules[0]["active"] is True


def test_the_drift_run_is_monday_after_the_daily_run_and_done_before_the_watchdog() -> None:
    """D-088: Monday 07:00 Chicago; its 30-minute limit ends before the 08:00 check (D-058)."""
    [schedule] = _drift()["schedules"]
    minute, hour, day, month, weekday = schedule["cron"].split()
    assert (minute, day, month, weekday) == ("0", "*", "*", "1")
    assert int(hour) > ISSUE_HOUR_LOCAL
    timeout = timedelta(seconds=_drift()["work_pool"]["job_variables"]["timeout"])
    assert timedelta(hours=int(hour)) + timeout <= timedelta(hours=WATCHDOG_CHECK_HOUR)
    assert schedule["timezone"] == str(ISSUE_TZ)
    assert schedule["active"] is True


@pytest.mark.parametrize("name", DEPLOYMENTS)
def test_only_the_schedule_publishes(name: str) -> None:
    """A manual run uses the deployment's parameters: a dry run (the owner's rule)."""
    deployment = _deployment(name)
    assert deployment.get("parameters", {}).get("publish", False) is False
    assert deployment["schedules"][0]["parameters"] == {"publish": True}


def test_the_entrypoint_is_the_thin_flow(daily: ModuleType) -> None:
    path, _, name = _daily()["entrypoint"].partition(":")
    assert daily.__file__ is not None
    assert (ROOT / path).resolve() == Path(daily.__file__).resolve()
    assert getattr(daily, name).name == "daily-forecast"


def test_the_drift_entrypoint_is_its_thin_flow(drift_flow: ModuleType) -> None:
    path, _, name = _drift()["entrypoint"].partition(":")
    assert drift_flow.__file__ is not None
    assert (ROOT / path).resolve() == Path(drift_flow.__file__).resolve()
    assert getattr(drift_flow, name).name == "weekly-drift"


@pytest.mark.parametrize("name", DEPLOYMENTS)
def test_it_runs_on_the_managed_pool(name: str) -> None:
    assert _deployment(name)["work_pool"]["name"] == "managed-pool"


def test_code_comes_from_this_repository_main_branch() -> None:
    clones = _steps("prefect.deployments.steps.git_clone")
    assert clones == [
        {
            "id": "clone",
            "repository": "https://github.com/siddharthps/pm25-forecast.git",
            "branch": "main",
        }
    ]


def test_dependencies_come_from_the_lock_export_then_the_package_alone() -> None:
    installs = _steps("prefect.deployments.steps.pip_install_requirements")
    assert installs == [
        {"directory": "{{ clone.directory }}", "requirements_file": "requirements/prefect-run.txt"}
    ]
    scripts = _steps("prefect.deployments.steps.run_shell_script")
    assert scripts == [{"directory": "{{ clone.directory }}", "script": "pip install --no-deps ."}]
    names = [next(iter(step)) for step in _config()["pull"]]
    assert names == [
        "prefect.deployments.steps.git_clone",
        "prefect.deployments.steps.pip_install_requirements",
        "prefect.deployments.steps.run_shell_script",
    ]


def test_the_daily_run_uses_the_shared_pull_steps() -> None:
    assert "pull" not in _daily()


def test_the_drift_run_installs_its_own_requirements_then_the_package_alone() -> None:
    """Its own pull replaces the shared one (Prefect 3: a deployment's `pull` wins)."""
    pull = _drift()["pull"]
    names = [next(iter(step)) for step in pull]
    assert names == [
        "prefect.deployments.steps.git_clone",
        "prefect.deployments.steps.pip_install_requirements",
        "prefect.deployments.steps.run_shell_script",
    ]
    clones = _steps("prefect.deployments.steps.git_clone", pull)
    assert clones == _steps("prefect.deployments.steps.git_clone")
    installs = _steps("prefect.deployments.steps.pip_install_requirements", pull)
    assert installs == [
        {
            "directory": "{{ clone.directory }}",
            "requirements_file": "requirements/prefect-drift.txt",
        }
    ]
    scripts = _steps("prefect.deployments.steps.run_shell_script", pull)
    assert scripts == _steps("prefect.deployments.steps.run_shell_script")


def test_the_requirements_file_matches_uv_lock() -> None:
    assert REQUIREMENTS.read_text(encoding="utf-8") == uv_export(PREFECT_EXPORT), (
        "regenerate: " + " ".join(PREFECT_EXPORT) + " > requirements/prefect-run.txt"
    )


def test_the_drift_requirements_file_matches_uv_lock() -> None:
    assert DRIFT_REQUIREMENTS.read_text(encoding="utf-8") == uv_export(DRIFT_EXPORT), (
        "regenerate: " + " ".join(DRIFT_EXPORT) + " > requirements/prefect-drift.txt"
    )


def test_the_drift_run_installs_the_daily_pins_plus_evidently() -> None:
    daily, weekly = _pins(REQUIREMENTS), _pins(DRIFT_REQUIREMENTS)
    assert "evidently" in weekly
    assert "evidently" not in daily
    assert {k: weekly[k] for k in daily} == daily, "the same versions as the daily run"


@pytest.mark.parametrize("path", [REQUIREMENTS, DRIFT_REQUIREMENTS], ids=lambda p: p.name)
def test_every_requirement_is_pinned_and_hashed(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    pins = re.findall(r"^([A-Za-z0-9_.-]+)==\S+", text, flags=re.MULTILINE)
    assert "prefect" in pins and "pandas" in pins and "torch" in pins
    assert "airwatch" not in pins
    header, *blocks = re.split(r"\n(?=[A-Za-z0-9_.-]+==)", text.strip())
    assert header.split() == INDEXES, "PyPI, then PyTorch's CPU wheels; no other pip option"
    assert blocks
    assert all("--hash=sha256:" in b for b in blocks)


@pytest.mark.parametrize("name", DEPLOYMENTS)
def test_no_secret_value_is_in_the_deployment(name: str) -> None:
    text = PREFECT_YAML.read_text(encoding="utf-8")
    env = _env(name)
    assert env, "guards the guard: the env must be found where Prefect reads it"
    assert not {k for k in env if re.search(r"KEY|SECRET|TOKEN|PASSWORD|EMAIL", k)}
    assert "AKIA" not in text
    assert "prefect.blocks.secret" not in text, "resolved at deploy time and stored: load at run"


@pytest.mark.parametrize("name", DEPLOYMENTS)
def test_our_own_logs_reach_prefect(name: str) -> None:
    env = _env(name)
    assert env["PREFECT_LOGGING_EXTRA_LOGGERS"] == "airwatch"


@pytest.mark.parametrize("name", DEPLOYMENTS)
def test_the_image_pins_the_projects_python(name: str) -> None:
    """D-026: the run uses the Python we test on, never Prefect's moving default."""
    python = ".".join((ROOT / ".python-version").read_text(encoding="utf-8").split(".")[:2])
    image = _deployment(name)["work_pool"]["job_variables"]["image"]
    assert image == f"prefecthq/prefect:3-python{python}"


@pytest.mark.parametrize("name", DEPLOYMENTS)
def test_a_hung_run_is_stopped_within_30_minutes(name: str) -> None:
    """The pool's default is 24 h: one hung run could burn ~1,440 of the 500 free minutes (#63)."""
    assert _deployment(name)["work_pool"]["job_variables"]["timeout"] <= 1800


def test_pip_never_gets_a_bare_template_value() -> None:
    """`{{ clone.directory }}` is a bare folder name, which pip reads as a PyPI package (#66)."""
    scripts = _steps("prefect.deployments.steps.run_shell_script")
    scripts += _steps("prefect.deployments.steps.run_shell_script", _drift()["pull"])
    for step in scripts:
        for word in step["script"].split():
            assert not word.startswith("{{"), f"pip target {word!r} would be read as a package name"

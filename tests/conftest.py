"""Shared test setup.

Hypothesis runs derandomized, so the core suite is repeatable: the same examples every run, on
every machine. Run `pytest --hypothesis-profile=explore` locally to search with fresh random
examples; save any shrunk failure in tests/regressions/ as an ordinary test.

The Prefect flow modules come through the `daily` and `drift_flow` fixtures, not top-level
imports: every worker collects every file, and importing Prefect costs each about 2 s (#83,
test_suite_speed.py). Every test using either fixture joins the `prefect` xdist group, so with
`--dist loadgroup` one worker pays the import instead of two or three (#124: about 2 s off the
suite, paired runs).
MLflow is the same (#23): about 2.4 s to import through the `tracking` fixture, and 4 to 10 s
to build each new store (about 80 migration steps), so the run builds one `mlflow_template`
under a file lock and each test copies it. Those tests, and any other using `tracking` (#184),
carry `mlflow` and run outside the core suite, in their own CI job (D-068). torch is the same
(4.6 s): the LSTM's and the TCN's tests carry `lstm`, and `tests.lstm_guard` fails any other
test that loads it (D-075, D-076).

Groups don't take effect yet: with pytest 9.2, xdist 3.8.0 drops them, so `--dist loadgroup`
sends no group to one worker. Upstream's fix awaits a release (D-069);
test_suite_speed.py's strict xfail fails once a locked release applies groups. Meanwhile the
suite distributes with `--dist loadfile` (D-085): each file's one-time imports (moto, boto's
service models, Prefect) are paid by one worker, not twelve.
"""

import importlib
from pathlib import Path
from types import ModuleType

import pytest
from filelock import FileLock
from hypothesis import settings

pytest_plugins = ["pytester", "tests.suite_budget", "tests.lstm_guard", "tests.encoding_guard"]

settings.register_profile("default", derandomize=True, print_blob=True)
settings.register_profile("explore", max_examples=2_000, print_blob=True)
settings.load_profile("default")


@pytest.fixture(scope="session")
def daily() -> ModuleType:
    return importlib.import_module("airwatch.flows.daily")


@pytest.fixture(scope="session")
def drift_flow() -> ModuleType:
    return importlib.import_module("airwatch.flows.drift")


@pytest.fixture(scope="session")
def tracking() -> ModuleType:
    return importlib.import_module("airwatch.training.tracking")


@pytest.fixture(scope="session")
def mlflow_template(
    tmp_path_factory: pytest.TempPathFactory, worker_id: str, tracking: ModuleType
) -> Path:
    """An empty, fully migrated MLflow store, built once per run whatever the workers."""
    base = tmp_path_factory.getbasetemp()
    root = base if worker_id == "master" else base.parent
    template = root / "mlflow-template.db"
    with FileLock(f"{template}.lock"):
        if not template.is_file():
            tracking.run_exists(template, "0" * 32)
    return template


PREFECT_GROUP = "prefect"


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Before xdist's own hook, which reads each test's group marker, and before `-m`
    deselects: a test building a real MLflow store, or importing MLflow through `tracking`, must
    carry `mlflow` (D-068, #184)."""
    for item in items:
        fixtures = getattr(item, "fixturenames", ())
        if "daily" in fixtures or "drift_flow" in fixtures:
            item.add_marker(pytest.mark.xdist_group(PREFECT_GROUP))
        if "mlflow_template" in fixtures and item.get_closest_marker("mlflow") is None:
            raise pytest.UsageError(f"{item.nodeid} builds an MLflow store: mark it mlflow (D-068)")
        if "tracking" in fixtures and item.get_closest_marker("mlflow") is None:
            raise pytest.UsageError(f"{item.nodeid} imports MLflow: mark it mlflow (#184)")

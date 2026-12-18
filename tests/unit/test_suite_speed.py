"""The core suite stays under its 35 s goal (SPEC § Testing, D-035, D-071, #83).

Each worker collects every test file, so an import at the top of a test file is paid once
per worker. Prefect alone took about 2 s per worker, to collect a handful of tests. Those tests
import it through the `daily` fixture instead, so only a worker that runs one pays.
MLflow (about 2.4 s) comes through the `tracking` fixture the same way (#23).
"""

import ast
from pathlib import Path
from types import ModuleType

import pytest

TESTS = Path(__file__).resolve().parents[1]
HEAVY = ("prefect", "airwatch.flows", "mlflow", "airwatch.training.tracking")


def _top_level_imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            names.update(f"{node.module}.{alias.name}" for alias in node.names)
    return names


def _heavy(names: set[str]) -> set[str]:
    return {n for n in names if any(n == h or n.startswith(f"{h}.") for h in HEAVY)}


def test_the_heavy_check_sees_both_import_forms(tmp_path: Path) -> None:
    sample = tmp_path / "test_x.py"
    sample.write_text(
        "import prefect\nfrom airwatch.flows import daily\nimport os\n"
        "def f():\n    import prefect.runtime\n",
        encoding="utf-8",
    )
    assert _heavy(_top_level_imports(sample)) == {
        "prefect",
        "airwatch.flows",
        "airwatch.flows.daily",
    }


def test_no_test_file_imports_prefect_at_the_top() -> None:
    files = sorted(TESTS.rglob("*.py"))
    assert len(files) > 20, "discovery broke: nothing to guard"
    found = {
        p.relative_to(TESTS).as_posix(): sorted(heavy)
        for p in files
        if (heavy := _heavy(_top_level_imports(p)))
    }
    assert not found, f"import these through the `daily` or `tracking` fixture: {found}"


def test_every_prefect_test_shares_one_worker(
    request: pytest.FixtureRequest, daily: ModuleType
) -> None:
    """#124: the `daily` fixture's users are one xdist group, kept for when a release applies
    groups (D-069). #222: the suite distributes by file meanwhile, measured fastest on 12
    workers (D-085), so a file's one-time imports are paid by one worker."""
    marker = request.node.get_closest_marker("xdist_group")
    assert marker is not None
    assert marker.args == ("prefect",)
    assert daily.__name__ == "airwatch.flows.daily"
    addopts = request.config.getini("addopts")
    assert addopts[addopts.index("--dist") + 1] == "loadfile"


GROUPED_CONFTEST = """
import pytest


@pytest.fixture
def heavy():
    return "heavy"


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items):
    for item in items:
        if "heavy" in item.fixturenames:
            item.add_marker(pytest.mark.xdist_group("g"))
"""

GROUPED = """
import os
from pathlib import Path

import pytest


def _seen(name):
    Path(os.environ["SEEN_DIR"], name).write_text(
        os.environ["PYTEST_XDIST_WORKER"], encoding="utf-8"
    )


@pytest.mark.parametrize("i", range(12))
def test_grouped(i, heavy):
    _seen(f"g{i}.txt")


@pytest.mark.parametrize("i", range(12))
def test_free(i):
    _seen(f"f{i}.txt")


@pytest.mark.parametrize("i", range(6))
@pytest.mark.skipme
def test_deselected(i, heavy):
    _seen(f"d{i}.txt")
"""


def test_a_group_runs_on_one_worker(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """With `--dist loadgroup`, twelve tests in one group run on a single worker (D-069, #160).

    The group comes as ours does: a `tryfirst` hook adds it by fixture, and `-m` deselects
    tests after it (pytest-xdist#1399). Checks what the scheduler does, not a node ID's
    spelling; under pytest 9.2 with xdist 3.8.0 the group ran on both workers."""
    seen = tmp_path / "seen"
    seen.mkdir()
    monkeypatch.setenv("SEEN_DIR", str(seen))
    pytester.makeconftest(GROUPED_CONFTEST)
    pytester.makeini("[pytest]\nmarkers =\n    skipme: deselected by -m\n")
    pytester.makepyfile(GROUPED)
    result = pytester.runpytest_subprocess(
        "-n", "2", "--dist", "loadgroup", "-m", "not skipme", "-p", "no:cacheprovider"
    )
    result.assert_outcomes(passed=24)
    grouped = {p.read_text(encoding="utf-8") for p in seen.glob("g*.txt")}
    free = {p.read_text(encoding="utf-8") for p in seen.glob("f*.txt")}
    assert len(list(seen.glob("g*.txt"))) == 12
    assert not list(seen.glob("d*.txt"))
    assert len(grouped) == 1, f"one group ran on {sorted(grouped)}"
    assert grouped | free <= {"gw0", "gw1"}


def test_the_suite_runs_one_worker_per_logical_cpu(request: pytest.FixtureRequest) -> None:
    """D-071: `-n auto`, so 12 workers on the owner's PC (about 31 s, against about 36 s on 4)
    and 4 on CI's 4-vCPU runners, as before."""
    addopts = request.config.getini("addopts")
    assert addopts[addopts.index("-n") + 1] == "auto"


def test_the_core_suite_leaves_out_the_mlflow_tests(request: pytest.FixtureRequest) -> None:
    """D-068: building a real MLflow store costs about 10 s with coverage; those tests carry
    `mlflow` and run in their own CI job (`uv run pytest -m mlflow -n 0`). The LSTM's tests
    (`lstm`, D-075), the drift report's (`evidently`, D-086) and the page's browser check
    (`browser`, D-098) are left out the same way."""
    addopts = request.config.getini("addopts")
    expected = "not slow and not live and not mlflow and not lstm and not evidently and not browser"
    assert addopts[addopts.index("-m") + 1] == expected
    assert (
        "mlflow: builds a real MLflow store or imports MLflow; its own CI job (D-068, #184)"
        in request.config.getini("markers")
    )

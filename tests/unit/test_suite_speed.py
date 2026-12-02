"""The core suite stays under its 30 s budget (SPEC § Testing, D-035, #83).

Each of the 4 workers collects every test file, so an import at the top of a test file is paid
4 times. Prefect alone took about 2 s per worker, to collect a handful of tests. Those tests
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
    """#124: the `daily` fixture's users are one xdist group, and the suite distributes by group."""
    marker = request.node.get_closest_marker("xdist_group")
    assert marker is not None
    assert marker.args == ("prefect",)
    assert daily.__name__ == "airwatch.flows.daily"
    addopts = request.config.getini("addopts")
    assert addopts[addopts.index("--dist") + 1] == "loadgroup"


@pytest.mark.xfail(
    strict=True,
    reason="pytest 9 builds node IDs from _id; xdist 3.8.0 sets _nodeid, so no group applies",
)
def test_a_group_marker_reaches_the_scheduler(
    request: pytest.FixtureRequest, daily: ModuleType
) -> None:
    """Fails (xfail) until xdist's rename takes effect again; then remove the mark (#23)."""
    assert daily.__name__ == "airwatch.flows.daily"
    assert hasattr(request.config, "workerinput"), "run with workers, as the suite does"
    assert request.node.nodeid.endswith("@prefect")


def test_the_core_suite_leaves_out_the_mlflow_tests(request: pytest.FixtureRequest) -> None:
    """D-068: building a real MLflow store costs about 10 s with coverage; those tests carry
    `mlflow` and run in their own CI job (`uv run pytest -m mlflow -n 0`)."""
    addopts = request.config.getini("addopts")
    assert addopts[addopts.index("-m") + 1] == "not slow and not live and not mlflow"
    assert "mlflow: builds a real MLflow store; its own CI job (D-068)" in request.config.getini(
        "markers"
    )

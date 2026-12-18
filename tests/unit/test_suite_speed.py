"""The core suite stays under its 35 s goal (SPEC § Testing, D-035, D-071, #83).

Each worker collects every test file, so an import at the top of a test file is paid once
per worker. Prefect alone took about 2 s per worker, to collect a handful of tests. Those tests
import it through the `daily` fixture instead, so only a worker that runs one pays.
MLflow (about 2.4 s) comes through the `tracking` fixture the same way (#23).
"""

import ast
from pathlib import Path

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


def test_the_suite_distributes_by_file_and_groups_nothing(request: pytest.FixtureRequest) -> None:
    """The suite runs each file on one worker (D-085), measured faster than an xdist group for
    the Prefect tests once groups worked (D-120, #160). Under `loadfile` a group marker is
    ignored without a word, as groups were under xdist 3.8.0 (D-069), so none may be added."""
    addopts = request.config.getini("addopts")
    assert addopts[addopts.index("--dist") + 1] == "loadfile"
    word = "xdist" + "_group"
    grouped = sorted(
        p.relative_to(TESTS).as_posix()
        for p in TESTS.rglob("*.py")
        if word in p.read_text(encoding="utf-8")
    )
    assert not grouped, f"xdist groups do nothing under loadfile (D-120): {grouped}"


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

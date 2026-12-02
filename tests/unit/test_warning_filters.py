"""The one warning pytest ignores stays narrow and temporary (D-067).

SQLAlchemy 2.1's `noload` deprecation comes from MLflow 3.18.0's own table mappings. It may only
ever come from someone else's code, and the exception ends when an MLflow release includes the
fix (mlflow/mlflow#27467).
"""

import importlib.metadata
import tomllib
from pathlib import Path

from packaging.version import Version

ROOT = Path(__file__).resolve().parents[2]
IGNORED = "ignore:The ``noload`` loader strategy is deprecated:sqlalchemy.exc.SADeprecationWarning"


def test_only_the_noload_deprecation_is_ignored() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["tool"]["pytest"]["ini_options"]["filterwarnings"] == ["error", IGNORED]


def test_our_own_code_never_uses_noload() -> None:
    hits = [p for p in (ROOT / "src").rglob("*.py") if "noload" in p.read_text(encoding="utf-8")]
    assert hits == []


def test_the_filter_is_removed_once_mlflow_ships_its_fix() -> None:
    installed = Version(importlib.metadata.version("mlflow"))
    assert installed <= Version("3.18.0"), (
        f"MLflow {installed} may include mlflow/mlflow#27467: remove D-067's filter and rerun"
    )

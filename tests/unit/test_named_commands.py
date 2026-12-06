"""Every `python -m airwatch.…` module the records name exists, unless marked a target (#187).

`notes/SPEC.md` § Commands lists target commands beside landed ones, and `DEVELOPMENT.md` is the
home of the ones that work (D-043). A module renamed or never built would leave a command that
fails; this test reads both files and imports nothing, so it stays fast and offline. A line
whose comment says `(target` names a module still to come and is skipped.
"""

import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FILES = ("notes/SPEC.md", "DEVELOPMENT.md")
MODULE = re.compile(r"python -m (airwatch(?:\.\w+)+)")


def named(text: str) -> list[tuple[str, bool]]:
    """(module, marked as a target) for each `python -m airwatch.…` in `text`, in order."""
    return [
        (match, "(target" in line) for line in text.splitlines() for match in MODULE.findall(line)
    ]


def test_it_finds_modules_and_target_marks() -> None:
    text = (
        "uv run python -m airwatch.a.b --x 1   # one\n"
        "x python -m airwatch.c && python -m airwatch.d.e  # (target, T27)\n"
        "python -m os\n"
    )
    assert named(text) == [("airwatch.a.b", False), ("airwatch.c", True), ("airwatch.d.e", True)]


@pytest.mark.parametrize("name", FILES)
def test_every_named_module_exists_unless_a_target(name: str) -> None:
    found = named((ROOT / name).read_bytes().decode("utf-8"))
    assert found, f"{name} names no airwatch module: the pattern no longer matches"
    missing = [m for m, target in found if not target and importlib.util.find_spec(m) is None]
    assert missing == [], f"{name} names modules that don't exist: {missing}"

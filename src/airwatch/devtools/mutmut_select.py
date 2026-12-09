"""Choose mutmut's mutants by module, with `pyproject.toml` left as committed (#248, D-048).

`mutmut run [MUTANT_NAMES]...` (3.9.0) runs only the mutants whose names match a pattern
(`fnmatch`), and stops when a pattern matches none. A mutant's name starts with its module's
dotted path, so `src/airwatch/monitoring/drift.py` becomes `airwatch.monitoring.drift.*`: the
dot after the module keeps `drift_job`'s mutants out.

The choice comes from the `MUTMUT_MODULES` environment variable: paths from `only_mutate`, split
by spaces, commas or lines. Empty means the whole list, and the job's longer time limit; a choice
of only spaces or commas is refused, so the limit and the list can't disagree. A path not in the
list is refused before mutmut starts. `mutmut results` lists every module's unkilled mutants,
unrun ones as "not checked", so `filter` keeps only the chosen modules' lines for the summary.

    MUTMUT_MODULES="src/airwatch/timeutil.py" python -m airwatch.devtools.mutmut_select patterns
"""

import argparse
import fnmatch
import os
import re
import sys
import tomllib
from collections.abc import Sequence
from pathlib import Path

from airwatch.errors import ReportableError

__all__ = ["MutmutSelectError", "keep", "main", "pattern", "patterns"]

ENV = "MUTMUT_MODULES"
_MUTANT_LINE = re.compile(r"^\s+(?P<name>\S+): ")


class MutmutSelectError(ReportableError):
    """A choice names no path, or a path that isn't in `only_mutate` (paths only)."""


def pattern(path: str) -> str:
    """The name pattern that matches every mutant of the module at `path`, and only those."""
    return path.removeprefix("src/").removesuffix(".py").replace("/", ".") + ".*"


def _paths(chosen: str) -> list[str]:
    return list(dict.fromkeys(p for p in re.split(r"[\s,]+", chosen) if p))


def patterns(chosen: str, listed: Sequence[str]) -> tuple[str, ...]:
    """The chosen paths' patterns in their order, each once; none for an empty choice."""
    paths = _paths(chosen)
    if chosen and not paths:
        raise MutmutSelectError("the choice names no path: leave it empty for the whole list")
    unknown = [p for p in paths if p not in listed]
    if unknown:
        raise MutmutSelectError(f"not in pyproject.toml's only_mutate: {', '.join(unknown)}")
    return tuple(pattern(p) for p in paths)


def keep(lines: Sequence[str], chosen: Sequence[str]) -> list[str]:
    """The `mutmut results` lines of the chosen patterns' mutants; every line for no choice."""
    if not chosen:
        return list(lines)
    kept = []
    for line in lines:
        found = _MUTANT_LINE.match(line)
        if found and any(fnmatch.fnmatch(found["name"], p) for p in chosen):
            kept.append(line)
    return kept


def _listed(pyproject: Path) -> list[str]:
    listed: list[str] = tomllib.loads(pyproject.read_text(encoding="utf-8"))["tool"]["mutmut"][
        "only_mutate"
    ]
    return listed


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("patterns", "describe", "filter"))
    parser.add_argument("--pyproject", type=Path, default=Path("pyproject.toml"))
    args = parser.parse_args(argv)
    listed = _listed(args.pyproject)
    chosen = os.environ.get(ENV, "")
    try:
        found = patterns(chosen, listed)
    except MutmutSelectError as error:
        print(error, file=sys.stderr)  # noqa: T201
        return 2
    if args.command == "patterns":
        for name in found:
            print(name)  # noqa: T201
    elif args.command == "describe":
        paths = ", ".join(_paths(chosen))
        print(f"Modules: {paths or f'the whole only_mutate list ({len(listed)})'}")  # noqa: T201
    else:
        for line in keep(sys.stdin.read().splitlines(), found):
            print(line)  # noqa: T201
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

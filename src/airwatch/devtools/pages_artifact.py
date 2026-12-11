"""Build the Pages artifact: the live page, plus the report in report/ when on (#82, D-096).

One builder for the Pages workflow, CI's dry run and this PC, so a dry run is the real build.
The page is copied byte for byte from `site/` (only its own files). With the report switched
on, the charts are drawn (D-094), the docs are built strictly into a cleaned `site_build/`, and
that build is copied into `report/`. Nothing is uploaded here: the workflow does that.

A manifest is each file's sha256 by its path, so two builds compare by content, never by the
tar's timestamps. `compare` passes two trees that differ only by files added under one folder:
the switched-on build against the switched-off one.

    python -m airwatch.devtools.pages_artifact build --out _site --report false
    python -m airwatch.devtools.pages_artifact compare OLD NEW --added-under report
"""

import argparse
import hashlib
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from airwatch.errors import ReportableError

__all__ = [
    "PAGE_FILES",
    "PagesArtifactError",
    "assemble",
    "build_report",
    "compare",
    "main",
    "manifest",
]

PAGE_FILES = ("index.html", "app.js", "style.css", "basemap.json")
REPORT_DIR = "report"
DOCS_BUILD = "site_build"

Runner = Callable[..., subprocess.CompletedProcess[Any]]


class PagesArtifactError(ReportableError):
    """The artifact can't be built as asked (paths and step names only)."""


def manifest(root: Path) -> dict[str, str]:
    """Each file's sha256 under `root`, by its posix path from `root`, in path order."""
    files = {p.relative_to(root).as_posix(): p for p in root.rglob("*") if p.is_file()}
    return {name: hashlib.sha256(files[name].read_bytes()).hexdigest() for name in sorted(files)}


def compare(
    old: Mapping[str, str], new: Mapping[str, str], added_under: str | None = None
) -> list[str]:
    """Every difference, changed and removed before added; files added under a folder pass."""
    prefix = None if added_under is None else added_under.rstrip("/") + "/"
    changed = [f"changed: {n}" for n in sorted(old) if n in new and new[n] != old[n]]
    removed = [f"removed: {n}" for n in sorted(old) if n not in new]
    added = [
        f"added: {n}"
        for n in sorted(new)
        if n not in old and (prefix is None or not n.startswith(prefix))
    ]
    return changed + removed + added


def assemble(out: Path, site: Path, report: Path | None) -> None:
    """Write the artifact into `out` (absent or empty): the page, and `report` under report/."""
    if out.exists() and any(out.iterdir()):
        raise PagesArtifactError(f"{out.name} is not empty")
    for name in PAGE_FILES:
        if not (site / name).is_file():
            raise PagesArtifactError(f"the page has no {name}")
    if report is not None and not (report / "index.html").is_file():
        raise PagesArtifactError("the report build has no index.html")
    out.mkdir(parents=True, exist_ok=True)
    for name in PAGE_FILES:
        shutil.copyfile(site / name, out / name)
    if report is not None:
        shutil.copytree(report, out / REPORT_DIR)


def build_report(root: Path, run: Runner = subprocess.run) -> Path:
    """Draw the charts, then build the docs strictly into a cleaned `site_build/`; return it."""
    built = root / DOCS_BUILD
    shutil.rmtree(built, ignore_errors=True)
    steps = (
        ([sys.executable, "-m", "airwatch.evaluation.draw"], "drawing the charts failed"),
        ([sys.executable, "-m", "zensical", "build", "--strict"], "the strict docs build failed"),
    )
    for command, failed in steps:
        done = run(command, cwd=root, check=False)
        if done.returncode != 0:
            raise PagesArtifactError(f"{failed} (exit {done.returncode})")
    return built


def _build(out: Path, report_on: bool) -> None:
    root = Path()
    report = build_report(root) if report_on else None
    assemble(out, root / "site", report)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build")
    build.add_argument("--out", type=Path, required=True)
    build.add_argument("--report", choices=("true", "false"), required=True)
    check = commands.add_parser("compare")
    check.add_argument("old", type=Path)
    check.add_argument("new", type=Path)
    check.add_argument("--added-under")
    listing = commands.add_parser("manifest")
    listing.add_argument("root", type=Path)
    args = parser.parse_args(argv)
    if args.command == "build":
        try:
            _build(args.out, args.report == "true")
        except PagesArtifactError as error:
            print(error, file=sys.stderr)  # noqa: T201
            return 2
        return 0
    if args.command == "manifest":
        for name, digest in manifest(args.root).items():
            print(f"{digest}  {name}")  # noqa: T201
        return 0
    problems = compare(manifest(args.old), manifest(args.new), args.added_under)
    for line in problems:
        print(line)  # noqa: T201
    if problems:
        return 1
    extra = f", except added under {args.added_under.rstrip('/')}/" if args.added_under else ""
    print(f"same files{extra}")  # noqa: T201
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

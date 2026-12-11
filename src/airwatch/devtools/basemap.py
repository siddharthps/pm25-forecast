"""Build the page map's faint background from US Census Bureau files (#296).

The Census files are public domain. Three of them, each pinned by its sha256, give the
main freeways (I-10, I-17, Loops 101 and 202), the Maricopa and Pinal county outlines, and a
few city names at the Census internal point. Lines are simplified (Douglas-Peucker) and
rounded, and freeways are cut to a box around the monitors. The result is one small JSON file
in `site/`, served with the page from its own origin, so the CSP and the no-outside-request
check stay as they are.

The same pinned inputs always give the same bytes: `--check` rebuilds and compares with the
committed file. Downloads go to the gitignored `data/basemap/raw/`, and a file whose sha256
differs from the pin is refused.

    python -m airwatch.devtools.basemap            # fetch what's missing, write the file
    python -m airwatch.devtools.basemap --check    # rebuild and compare, writing nothing
"""

import argparse
import hashlib
import itertools
import json
import math
import sys
import urllib.request
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import shapefile

from airwatch.errors import ReportableError

__all__ = [
    "BBOX",
    "COUNTIES",
    "FREEWAYS",
    "PLACES",
    "SOURCES",
    "BasemapError",
    "Source",
    "build",
    "clip_runs",
    "encode",
    "main",
    "simplify",
]

VERSION = 1
RAW = Path("data") / "basemap" / "raw"
OUT = Path("site") / "basemap.json"
TIGER = "https://www2.census.gov/geo/tiger/"
CREDIT = "US Census Bureau, 2025 TIGER/Line and cartographic boundary files (public domain)"
STATE = "04"
BBOX = (-112.45, 32.75, -111.55, 33.75)
TOLERANCE_DEG = 0.0001
DIGITS = 4
FREEWAYS = {
    "I- 10": "I-10",
    "I- 17": "I-17",
    "State Rte 101": "Loop 101",
    "State Rte 202": "Loop 202",
}
COUNTIES = {"013": "Maricopa", "021": "Pinal"}
PLACES = ("Phoenix", "Glendale", "Scottsdale", "Tempe", "Mesa", "Casa Grande")
TIMEOUT_S = 60
LINE_MIN = 2

Point = tuple[float, float]
Line = list[Point]


@dataclass(frozen=True)
class Source:
    """One pinned Census file: the layer it gives, where it lives, and its sha256."""

    layer: str
    path: str
    sha256: str

    @property
    def url(self) -> str:
        return TIGER + self.path

    @property
    def name(self) -> str:
        return self.path.rsplit("/", 1)[-1]


SOURCES = (
    Source(
        "freeways",
        "TIGER2025/PRISECROADS/tl_2025_04_prisecroads.zip",
        "cbcea97b375bd62233b6ee6070c94b119e964f4bdf00eedc9ca3c90ae719d0bd",
    ),
    Source(
        "counties",
        "GENZ2025/shp/cb_2025_us_county_500k.zip",
        "aa976c00b181939755d0da757f4c7c2dc0103c3b3b4530fb2a91c2bb62fc777c",
    ),
    Source(
        "places",
        "TIGER2025/PLACE/tl_2025_04_place.zip",
        "7c52a87725285cd6e6655daf6cf733c37942256bc7e190ac01ddb174a0acd330",
    ),
)


class BasemapError(ReportableError):
    """The basemap can't be built as asked (file names, layers and counts only)."""


def _distance_to_segment(p: Point, a: Point, b: Point) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    if dx == 0 and dy == 0:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy)))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


def simplify(points: Sequence[Point], tolerance: float) -> Line:
    """Douglas-Peucker: keep both ends, and every point farther than `tolerance` from the
    line its neighbours kept would draw. No dropped point is farther than `tolerance`."""
    if len(points) <= LINE_MIN:
        return list(points)
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        first, last = stack.pop()
        far, at = 0.0, first
        for i in range(first + 1, last):
            d = _distance_to_segment(points[i], points[first], points[last])
            if d > far:
                far, at = d, i
        if far > tolerance:
            keep[at] = True
            stack.extend(((first, at), (at, last)))
    return [p for p, k in zip(points, keep, strict=True) if k]


def _inside(p: Point, bbox: tuple[float, float, float, float]) -> bool:
    west, south, east, north = bbox
    return west <= p[0] <= east and south <= p[1] <= north


def clip_runs(points: Sequence[Point], bbox: tuple[float, float, float, float]) -> list[Line]:
    """The line's runs of segments with an end inside `bbox`; a run keeps its first point
    outside, so a line never stops short of the box's edge."""
    runs: list[Line] = []
    current: Line = []
    for a, b in itertools.pairwise(points):
        if _inside(a, bbox) or _inside(b, bbox):
            if not current:
                current = [a]
            current.append(b)
        elif current:
            runs.append(current)
            current = []
    if current:
        runs.append(current)
    return runs


def _round(line: Iterable[Point]) -> Line:
    out: Line = []
    for x, y in line:
        p = (round(x, DIGITS), round(y, DIGITS))
        if not out or out[-1] != p:
            out.append(p)
    return out


def _parts(shape: Any) -> list[Line]:
    points = [(float(x), float(y)) for x, y in shape.points]
    starts = [*shape.parts, len(points)]
    return [points[s:e] for s, e in itertools.pairwise(starts)]


def freeways(reader: Any) -> list[dict[str, Any]]:
    """The four freeways, by their shown name, each line simplified, cut to `BBOX` and rounded;
    the same line under one name is kept once."""
    lines: dict[str, set[tuple[Point, ...]]] = {name: set() for name in FREEWAYS.values()}
    for item in reader.iterShapeRecords():
        shown = FREEWAYS.get(item.record["FULLNAME"])
        if shown is None:
            continue
        for part in _parts(item.shape):
            for run in clip_runs(simplify(part, TOLERANCE_DEG), BBOX):
                rounded = _round(run)
                if len(rounded) >= LINE_MIN:
                    lines[shown].add(tuple(rounded))
    missing = [name for name, found in lines.items() if not found]
    if missing:
        raise BasemapError(f"no line in the box for {', '.join(missing)}")
    return [
        {"name": name, "lines": [list(map(list, line)) for line in sorted(found)]}
        for name, found in lines.items()
    ]


def counties(reader: Any) -> list[dict[str, Any]]:
    """Maricopa's and Pinal's whole outlines, simplified and rounded: whole, so the page can
    test a point against them."""
    found: dict[str, list[Line]] = {}
    for item in reader.iterShapeRecords():
        record = item.record
        if record["STATEFP"] != STATE or record["COUNTYFP"] not in COUNTIES:
            continue
        found[record["COUNTYFP"]] = [_round(simplify(p, TOLERANCE_DEG)) for p in _parts(item.shape)]
    missing = [COUNTIES[c] for c in COUNTIES if c not in found]
    if missing:
        raise BasemapError(f"no outline for {', '.join(missing)}")
    return [
        {"county": code, "name": name, "rings": [list(map(list, r)) for r in found[code]]}
        for code, name in COUNTIES.items()
    ]


def places(reader: Any) -> list[dict[str, Any]]:
    """The named cities at the Census internal point, in `PLACES` order."""
    found: dict[str, Point] = {}
    for record in reader.iterRecords():
        if record["NAME"] in PLACES and record["NAME"] not in found:
            found[record["NAME"]] = (
                round(float(record["INTPTLON"]), DIGITS),
                round(float(record["INTPTLAT"]), DIGITS),
            )
    missing = [name for name in PLACES if name not in found]
    if missing:
        raise BasemapError(f"no internal point for {', '.join(missing)}")
    return [{"name": name, "at": list(found[name])} for name in PLACES]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(raw: Path) -> None:
    """Every source is in `raw`, byte for byte the pinned file."""
    for source in SOURCES:
        path = raw / source.name
        if not path.is_file():
            raise BasemapError(f"{source.name} is not in {raw.as_posix()}")
        if _sha256(path) != source.sha256:
            raise BasemapError(f"{source.name} is not the pinned file (sha256 differs)")


def build(raw: Path) -> dict[str, Any]:
    """The basemap document from the pinned files in `raw`."""
    verify(raw)
    readers = {s.layer: shapefile.Reader(str(raw / s.name)) for s in SOURCES}
    try:
        return {
            "version": VERSION,
            "credit": CREDIT,
            "sources": [{"url": s.url, "sha256": s.sha256} for s in SOURCES],
            "bbox": list(BBOX),
            "counties": counties(readers["counties"]),
            "freeways": freeways(readers["freeways"]),
            "places": places(readers["places"]),
        }
    finally:
        for reader in readers.values():
            reader.close()


def encode(document: dict[str, Any]) -> bytes:
    """Compact JSON, ASCII, one trailing newline: the same document is the same bytes."""
    return (json.dumps(document, ensure_ascii=True, separators=(",", ":")) + "\n").encode()


def download(raw: Path) -> int:
    """Fetch every source not yet in `raw`; return how many were fetched."""
    raw.mkdir(parents=True, exist_ok=True)
    fetched = 0
    for source in SOURCES:
        path = raw / source.name
        if path.is_file():
            continue
        try:
            with urllib.request.urlopen(source.url, timeout=TIMEOUT_S) as response:  # noqa: S310
                path.write_bytes(response.read())
        except OSError as error:
            failed = f"downloading {source.name} failed ({type(error).__name__})"
            raise BasemapError(failed) from None
        fetched += 1
    return fetched


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="compare with the committed file")
    args = parser.parse_args(argv)
    try:
        fetched = download(RAW)
        data = encode(build(RAW))
    except BasemapError as error:
        print(f"basemap: {error}", file=sys.stderr)  # noqa: T201
        return 1
    if args.check:
        same = OUT.is_file() and OUT.read_bytes() == data
        verdict = "matches" if same else "differs from"
        print(f"basemap: {OUT.as_posix()} {verdict} the rebuild")  # noqa: T201
        return 0 if same else 1
    OUT.write_bytes(data)
    print(f"basemap: fetched {fetched}, wrote {OUT.as_posix()} ({len(data):,} bytes)")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main())

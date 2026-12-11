"""The basemap builder's rules pinned to exact outputs (#296), so no mutant passes them.

The property tests prove the line rules' bounds; these fix the exact points kept, the box's
edges, the messages and the bytes, on hand-worked cases.
"""

import io
import json
import sys
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import pytest
import shapefile

from airwatch.devtools import basemap as bm
from airwatch.devtools.basemap import _distance_to_segment, _inside, _round, clip_runs, simplify


@pytest.mark.parametrize(
    ("p", "a", "b", "expected"),
    [
        ((3.0, 4.0), (0.0, 0.0), (0.0, 0.0), 5.0),
        ((4.0, 6.0), (1.0, 2.0), (1.0, 2.0), 5.0),
        ((1.0, 2.0), (0.0, 0.0), (4.0, 0.0), 2.0),
        ((3.0, -1.5), (0.0, 0.0), (4.0, 0.0), 1.5),
        ((-3.0, 4.0), (0.0, 0.0), (4.0, 0.0), 5.0),
        ((7.0, -4.0), (0.0, 0.0), (4.0, 0.0), 5.0),
        ((1.0, 1.0), (0.0, 0.0), (2.0, 2.0), 0.0),
        ((0.0, 2.0), (0.0, 0.0), (2.0, 2.0), 2**0.5),
        ((5.0, 1.0), (1.0, 1.0), (1.0, 5.0), 4.0),
        ((2.0, 7.0), (1.0, 1.0), (1.0, 5.0), 5**0.5),
    ],
)
def test_distance_to_segment_is_the_nearest_point_of_the_segment(
    p: tuple[float, float], a: tuple[float, float], b: tuple[float, float], expected: float
) -> None:
    assert _distance_to_segment(p, a, b) == pytest.approx(expected, abs=1e-12)


def test_simplify_keeps_exactly_the_points_beyond_the_tolerance() -> None:
    line = [(0.0, 0.0), (1.0, 0.1), (2.0, -0.1), (3.0, 5.0), (4.0, 6.0), (5.0, 7.0), (6.0, 0.0)]
    assert simplify(line, 0.5) == [(0.0, 0.0), (2.0, -0.1), (3.0, 5.0), (5.0, 7.0), (6.0, 0.0)]
    assert simplify(line, 0.05) == [p for p in line if p != (4.0, 6.0)], (
        "on the line, so never kept"
    )
    assert simplify(line, 100.0) == [(0.0, 0.0), (6.0, 0.0)]


def test_simplify_keeps_a_point_only_strictly_beyond_the_tolerance() -> None:
    assert simplify([(0.0, 0.0), (1.0, 1.0), (2.0, 0.0)], 1.0) == [(0.0, 0.0), (2.0, 0.0)]
    assert simplify([(0.0, 0.0), (1.0, 1.0), (2.0, 0.0)], 0.999) == [
        (0.0, 0.0),
        (1.0, 1.0),
        (2.0, 0.0),
    ]


def test_simplify_picks_the_farthest_point_first_and_the_first_of_equals() -> None:
    line = [(0.0, 0.0), (1.0, 2.0), (2.0, 3.0), (3.0, 2.0), (4.0, 0.0)]
    assert simplify(line, 2.5) == [(0.0, 0.0), (2.0, 3.0), (4.0, 0.0)]
    tied = [(0.0, 0.0), (1.0, 3.0), (2.0, 0.0), (3.0, 3.0), (4.0, 0.0)]
    assert simplify(tied, 2.5) == [(0.0, 0.0), (1.0, 3.0), (4.0, 0.0)]
    assert simplify([(0.0, 0.0), (1.0, 3.0), (2.0, 3.0), (3.0, 0.0)], 10.0) == [
        (0.0, 0.0),
        (3.0, 0.0),
    ]


def test_simplify_returns_a_new_list_for_two_points_or_fewer() -> None:
    two = [(0.0, 0.0), (1.0, 1.0)]
    out = simplify(two, 0.0)
    assert out == two
    assert out is not two
    assert simplify([(0.0, 0.0)], 0.0) == [(0.0, 0.0)]
    assert simplify((), 0.0) == []
    assert simplify([(0.0, 0.0), (5.0, 5.0), (9.0, 0.0)], 0.0) == [
        (0.0, 0.0),
        (5.0, 5.0),
        (9.0, 0.0),
    ]


@pytest.mark.parametrize(
    ("p", "inside"),
    [
        ((-1.0, 0.0), True),
        ((1.0, 0.0), True),
        ((0.0, -2.0), True),
        ((0.0, 2.0), True),
        ((-1.0, -2.0), True),
        ((1.0, 2.0), True),
        ((-1.001, 0.0), False),
        ((1.001, 0.0), False),
        ((0.0, -2.001), False),
        ((0.0, 2.001), False),
    ],
)
def test_the_box_holds_its_own_edges_and_nothing_beyond(
    p: tuple[float, float], inside: bool
) -> None:
    assert _inside(p, (-1.0, -2.0, 1.0, 2.0)) is inside


def test_clip_runs_splits_where_the_line_leaves_and_keeps_an_end_inside() -> None:
    box = (0.0, 0.0, 10.0, 10.0)
    line = [(-5.0, 5.0), (-1.0, 5.0), (5.0, 5.0), (20.0, 5.0), (30.0, 5.0), (40.0, 5.0)]
    line += [(9.0, 9.0), (8.0, 8.0)]
    assert clip_runs(line, box) == [
        [(-1.0, 5.0), (5.0, 5.0), (20.0, 5.0)],
        [(40.0, 5.0), (9.0, 9.0), (8.0, 8.0)],
    ]
    assert clip_runs([(20.0, 20.0), (30.0, 30.0)], box) == []
    assert clip_runs([(1.0, 1.0)], box) == []


def test_round_drops_a_point_equal_to_the_one_before_once_rounded() -> None:
    assert _round([(1.00001, 2.00001), (1.00002, 2.0), (1.0, 2.0001), (1.00001, 2.00001)]) == [
        (1.0, 2.0),
        (1.0, 2.0001),
        (1.0, 2.0),
    ]


def _reader(kind: int, fields: list[tuple[str, int]], rows: list[tuple[Any, list[Any]]]) -> Any:
    parts = {ext: io.BytesIO() for ext in ("shp", "shx", "dbf")}
    writer = shapefile.Writer(**parts)
    writer.shapeType = kind
    for name, size in fields:
        writer.field(name, "C", size)
    for geometry, record in rows:
        if kind == shapefile.POLYLINE:
            writer.line(geometry)
        elif kind == shapefile.POLYGON:
            writer.poly(geometry)
        else:
            writer.point(0, 0)
        writer.record(*record)
    writer.close()
    for buffer in parts.values():
        buffer.seek(0)
    return shapefile.Reader(**parts)


A = [(-112.1, 33.4), (-112.0, 33.4)]
B = [(-111.9, 33.5), (-111.8, 33.5)]


def test_freeways_sorts_lines_drops_short_and_outside_runs_and_reads_every_part() -> None:
    rows = [
        ([B], ["Loop 202"]),
        ([B, A], ["I- 10"]),
        ([A], ["I- 10"]),
        ([[(-112.05, 33.45), (-112.05, 33.45)]], ["I- 10"]),
        ([[(-113.5, 34.5), (-113.4, 34.6)]], ["I- 10"]),
        ([A], ["I- 17"]),
        ([B], ["State Rte 101"]),
        ([A], ["State Rte 202"]),
        ([B], ["Loop 202"]),
    ]
    out = bm.freeways(_reader(shapefile.POLYLINE, [("FULLNAME", 100)], rows))
    assert out == [
        {"name": "I-10", "lines": [[list(p) for p in A], [list(p) for p in B]]},
        {"name": "I-17", "lines": [[list(p) for p in A]]},
        {"name": "Loop 101", "lines": [[list(p) for p in B]]},
        {"name": "Loop 202", "lines": [[list(p) for p in A]]},
    ]


def test_freeways_names_every_missing_one() -> None:
    rows = [([A], ["I- 10"]), ([A], ["State Rte 101"])]
    with pytest.raises(bm.BasemapError) as caught:
        bm.freeways(_reader(shapefile.POLYLINE, [("FULLNAME", 100)], rows))
    assert str(caught.value) == "no line in the box for I-17, Loop 202"


SQUARE = [(-112.5, 33.0), (-112.5, 33.8), (-111.5, 33.8), (-111.5, 33.0), (-112.5, 33.0)]
OTHER = [(-120.0, 36.0), (-120.0, 37.0), (-119.0, 37.0), (-120.0, 36.0)]
COUNTY_FIELDS = [("STATEFP", 2), ("COUNTYFP", 3)]


def test_counties_keeps_arizonas_two_in_order_with_every_ring() -> None:
    rows = [
        ([OTHER], ["06", "013"]),
        ([SQUARE, OTHER], ["04", "021"]),
        ([OTHER], ["04", "019"]),
        ([SQUARE], ["04", "013"]),
    ]
    out = bm.counties(_reader(shapefile.POLYGON, COUNTY_FIELDS, rows))
    ring = [list(p) for p in SQUARE]
    assert out == [
        {"county": "013", "name": "Maricopa", "rings": [ring]},
        {"county": "021", "name": "Pinal", "rings": [ring, [list(p) for p in OTHER]]},
    ]


def test_counties_names_every_missing_one() -> None:
    rows = [([SQUARE], ["06", "013"]), ([SQUARE], ["06", "021"])]
    with pytest.raises(bm.BasemapError) as caught:
        bm.counties(_reader(shapefile.POLYGON, COUNTY_FIELDS, rows))
    assert str(caught.value) == "no outline for Maricopa, Pinal"


PLACE_FIELDS = [("NAME", 100), ("INTPTLAT", 11), ("INTPTLON", 12)]


def test_places_takes_the_first_of_a_name_rounded_longitude_first_in_list_order() -> None:
    rows = [(None, [name, "+33.0000000", "-112.0000000"]) for name in reversed(bm.PLACES)]
    rows.insert(0, (None, ["Tempe", "+33.3884143", "-111.9317823"]))
    rows.append((None, ["Tempe", "+30.0", "-100.0"]))
    rows.append((None, ["Tucson", "+32.0", "-110.9"]))
    out = bm.places(_reader(shapefile.POINT, PLACE_FIELDS, rows))
    assert [p["name"] for p in out] == list(bm.PLACES)
    assert out[bm.PLACES.index("Tempe")]["at"] == [-111.9318, 33.3884]
    assert out[0]["at"] == [-112.0, 33.0]


def test_places_names_every_missing_one() -> None:
    rows = [(None, [name, "+33.0", "-112.0"]) for name in bm.PLACES[:4]]
    with pytest.raises(bm.BasemapError) as caught:
        bm.places(_reader(shapefile.POINT, PLACE_FIELDS, rows))
    assert str(caught.value) == "no internal point for Mesa, Casa Grande"


def test_encode_is_compact_ascii_with_one_newline() -> None:
    assert bm.encode({"a": [1, 2], "b": "Tempé"}) == b'{"a":[1,2],"b":"Temp\\u00e9"}\n'


def test_build_closes_every_reader_and_fills_every_field(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    closed: set[int] = set()
    opened = shapefile.Reader

    class Tracked(opened):  # type: ignore[misc,valid-type]
        def close(self) -> None:
            closed.add(id(self))
            super().close()

    monkeypatch.setattr(shapefile, "Reader", Tracked)
    monkeypatch.setattr(bm, "verify", lambda _: None)
    monkeypatch.setattr(bm, "counties", lambda _: ["counties"])
    monkeypatch.setattr(bm, "freeways", lambda _: ["freeways"])
    monkeypatch.setattr(bm, "places", lambda _: ["places"])
    for source in bm.SOURCES:
        parts = {ext: io.BytesIO() for ext in ("shp", "shx", "dbf")}
        writer = shapefile.Writer(**parts)
        writer.shapeType = shapefile.NULL
        writer.field("X", "C", 1)
        writer.close()
        with zipfile.ZipFile(tmp_path / source.name, "w") as archive:
            for ext, data in parts.items():
                archive.writestr(f"{source.name.removesuffix('.zip')}.{ext}", data.getvalue())
    doc = bm.build(tmp_path)
    assert doc == {
        "version": 1,
        "credit": bm.CREDIT,
        "sources": [{"url": s.url, "sha256": s.sha256} for s in bm.SOURCES],
        "bbox": [-112.45, 32.75, -111.55, 33.75],
        "counties": ["counties"],
        "freeways": ["freeways"],
        "places": ["places"],
    }
    assert list(doc) == ["version", "credit", "sources", "bbox", "counties", "freeways", "places"]
    assert len(closed) == len(bm.SOURCES)


def test_download_makes_nested_folders_skips_files_present_and_counts_each(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = tmp_path / "a" / "b"
    asked: list[str] = []

    class Response:
        def __enter__(self) -> "Response":
            return self

        def __exit__(self, *args: object) -> None:
            del args

        def read(self) -> bytes:
            return asked[-1].encode()

    def urlopen(url: str, timeout: float) -> Response:
        asked.append(f"{url} {timeout}")
        return Response()

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    raw.mkdir(parents=True)
    (raw / bm.SOURCES[0].name).write_bytes(b"kept")
    assert bm.download(raw) == len(bm.SOURCES) - 1
    assert asked == [f"{s.url} 60" for s in bm.SOURCES[1:]]
    assert (raw / bm.SOURCES[0].name).read_bytes() == b"kept"
    assert (raw / bm.SOURCES[2].name).read_bytes() == asked[1].encode()
    fresh = tmp_path / "c" / "d"
    asked.clear()
    assert bm.download(fresh) == len(bm.SOURCES)
    assert bm.download(fresh) == 0


def test_main_help_names_the_tool_and_the_check(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as done:
        bm.main(["--help"])
    assert done.value.code == 0
    text = " ".join(capsys.readouterr().out.split())
    assert "Build the page map's faint background from US Census Bureau files (#296)." in text
    assert "--check compare with the committed file" in text


def test_main_without_arguments_writes_and_says_how_much(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "site" / "basemap.json"
    out.parent.mkdir()
    monkeypatch.setattr(bm, "OUT", out)
    monkeypatch.setattr(bm, "download", lambda _: 2)
    monkeypatch.setattr(bm, "build", lambda _: {"k": "v" * 2000})
    monkeypatch.setattr(sys, "argv", ["basemap"])
    assert bm.main() == 0
    assert json.loads(out.read_bytes()) == {"k": "v" * 2000}
    assert capsys.readouterr().out == f"basemap: fetched 2, wrote {out.as_posix()} (2,009 bytes)\n"


def test_main_check_on_a_missing_file_differs_and_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "basemap.json"
    monkeypatch.setattr(bm, "OUT", out)
    monkeypatch.setattr(bm, "download", lambda _: 0)
    monkeypatch.setattr(bm, "build", lambda _: {})
    assert bm.main(["--check"]) == 1
    assert capsys.readouterr().out == f"basemap: {out.as_posix()} differs from the rebuild\n"
    assert not out.exists()
    out.write_bytes(b"{}\n")
    assert bm.main(["--check"]) == 0
    assert capsys.readouterr().out == f"basemap: {out.as_posix()} matches the rebuild\n"


def test_main_reports_a_failed_download_and_builds_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    def refused(_: Path) -> int:
        raise bm.BasemapError("downloading x failed (TimeoutError)")

    built: list[Path] = []
    monkeypatch.setattr(bm, "download", refused)
    monkeypatch.setattr(bm, "build", built.append)
    monkeypatch.setattr(bm, "OUT", tmp_path / "basemap.json")
    assert bm.main([]) == 1
    assert capsys.readouterr().err == "basemap: downloading x failed (TimeoutError)\n"
    assert built == []

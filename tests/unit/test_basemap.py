"""The page map's Census basemap builder (#296).

Small shapefiles written in `tmp_path` stand in for the Census files, so the readers, the pins
and `main` run offline; the committed `site/basemap.json` is checked against the pins.
"""

import hashlib
import io
import json
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import pytest
import shapefile

from airwatch.devtools import basemap as bm
from tests.repo_config import ROOT

INSIDE = [(-112.10, 33.45), (-112.00, 33.45), (-111.90, 33.46)]
OUTSIDE = [(-113.50, 34.50), (-113.40, 34.60)]


def _zip(folder: Path, name: str, write: Any) -> Path:
    parts = {ext: io.BytesIO() for ext in ("shp", "shx", "dbf")}
    writer = shapefile.Writer(**parts)
    write(writer)
    writer.close()
    path = folder / name
    with zipfile.ZipFile(path, "w") as archive:
        for ext, data in parts.items():
            archive.writestr(f"{name.removesuffix('.zip')}.{ext}", data.getvalue())
    return path


def _roads(writer: Any, names: tuple[str, ...] = tuple(bm.FREEWAYS)) -> None:
    writer.shapeType = shapefile.POLYLINE
    writer.field("FULLNAME", "C", 100)
    for name in names:
        writer.line([INSIDE])
        writer.record(name)
    writer.line([INSIDE])
    writer.record("Loop 202")
    writer.line([OUTSIDE])
    writer.record("I- 8")


def _counties(writer: Any, codes: tuple[str, ...] = tuple(bm.COUNTIES)) -> None:
    writer.shapeType = shapefile.POLYGON
    writer.field("STATEFP", "C", 2)
    writer.field("COUNTYFP", "C", 3)
    square = [(-112.5, 33.0), (-112.5, 33.8), (-111.5, 33.8), (-111.5, 33.0), (-112.5, 33.0)]
    for code in codes:
        writer.poly([square])
        writer.record("04", code)
    writer.poly([square])
    writer.record("06", "013")


def _places(writer: Any, names: tuple[str, ...] = bm.PLACES) -> None:
    writer.shapeType = shapefile.POINT
    writer.field("NAME", "C", 100)
    writer.field("INTPTLAT", "C", 11)
    writer.field("INTPTLON", "C", 12)
    for i, name in enumerate(names):
        writer.point(0, 0)
        writer.record(name, f"+33.{i}000001", f"-112.{i}000049")


def _raw(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **writers: Any) -> Path:
    raw = tmp_path / "raw"
    raw.mkdir()
    write = {"freeways": _roads, "counties": _counties, "places": _places} | writers
    pinned = []
    for source in bm.SOURCES:
        path = _zip(raw, source.name, write[source.layer])
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        pinned.append(bm.Source(source.layer, source.path, digest))
    monkeypatch.setattr(bm, "SOURCES", tuple(pinned))
    return raw


def test_build_keeps_the_four_freeways_both_counties_and_the_places_in_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    doc = bm.build(_raw(tmp_path, monkeypatch))
    assert doc["version"] == bm.VERSION
    assert [f["name"] for f in doc["freeways"]] == ["I-10", "I-17", "Loop 101", "Loop 202"]
    loop_202 = doc["freeways"][3]["lines"]
    assert loop_202 == [[[-112.1, 33.45], [-112.0, 33.45], [-111.9, 33.46]]], "kept once"
    assert [c["county"] for c in doc["counties"]] == ["013", "021"]
    assert [p["name"] for p in doc["places"]] == list(bm.PLACES)
    assert doc["places"][1]["at"] == [-112.1, 33.1], "rounded to the builder's digits"
    assert doc["sources"] == [{"url": s.url, "sha256": s.sha256} for s in bm.SOURCES]


def test_the_same_files_give_the_same_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = _raw(tmp_path, monkeypatch)
    first = bm.encode(bm.build(raw))
    assert first == bm.encode(bm.build(raw))
    assert first.endswith(b"}\n")
    assert first.isascii()


@pytest.mark.parametrize(
    ("layer", "writer", "message"),
    [
        ("freeways", lambda w: _roads(w, ("I- 10", "I- 17", "State Rte 202")), "for Loop 101$"),
        ("counties", lambda w: _counties(w, ("013",)), "no outline for Pinal"),
        ("places", lambda w: _places(w, bm.PLACES[:-1]), "no internal point for Casa Grande"),
    ],
)
def test_a_missing_feature_is_refused_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, layer: str, writer: Any, message: str
) -> None:
    raw = _raw(tmp_path, monkeypatch, **{layer: writer})
    with pytest.raises(bm.BasemapError, match=message):
        bm.build(raw)


def test_a_freeway_only_outside_the_box_counts_as_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def roads(writer: Any) -> None:
        writer.shapeType = shapefile.POLYLINE
        writer.field("FULLNAME", "C", 100)
        for name in bm.FREEWAYS:
            writer.line([OUTSIDE if name == "I- 17" else INSIDE])
            writer.record(name)

    raw = _raw(tmp_path, monkeypatch, freeways=roads)
    with pytest.raises(bm.BasemapError, match=r"^no line in the box for I-17$"):
        bm.build(raw)


def test_a_file_missing_or_not_the_pinned_one_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = _raw(tmp_path, monkeypatch)
    places = raw / bm.SOURCES[2].name
    places.write_bytes(places.read_bytes() + b"x")
    with pytest.raises(bm.BasemapError, match=r"tl_2025_04_place\.zip is not the pinned file"):
        bm.build(raw)
    places.unlink()
    with pytest.raises(bm.BasemapError, match=r"tl_2025_04_place\.zip is not in .*raw$"):
        bm.build(raw)


def test_download_fetches_only_what_is_missing_and_reports_a_failure_by_type(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = _raw(tmp_path, monkeypatch)
    (raw / bm.SOURCES[0].name).unlink()
    asked: list[str] = []

    class Response:
        def __enter__(self) -> "Response":
            return self

        def __exit__(self, *args: object) -> None:
            del args

        def read(self) -> bytes:
            return b"roads"

    def urlopen(url: str, timeout: float) -> Response:
        asked.append(url)
        assert timeout == bm.TIMEOUT_S
        return Response()

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    assert bm.download(raw) == 1
    assert asked == [bm.SOURCES[0].url]
    assert (raw / bm.SOURCES[0].name).read_bytes() == b"roads"

    def refused(url: str, timeout: float) -> Response:
        raise TimeoutError(f"{url} after {timeout} s")

    (raw / bm.SOURCES[0].name).unlink()
    monkeypatch.setattr(urllib.request, "urlopen", refused)
    with pytest.raises(bm.BasemapError) as caught:
        bm.download(raw)
    assert str(caught.value) == "downloading tl_2025_04_prisecroads.zip failed (TimeoutError)"


def test_main_writes_then_checks_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    raw = _raw(tmp_path, monkeypatch)
    out = tmp_path / "basemap.json"
    monkeypatch.setattr(bm, "RAW", raw)
    monkeypatch.setattr(bm, "OUT", out)
    assert bm.main([]) == 0
    assert out.read_bytes() == bm.encode(bm.build(raw))
    assert capsys.readouterr().out.startswith("basemap: fetched 0, wrote ")
    assert bm.main(["--check"]) == 0
    assert "matches" in capsys.readouterr().out
    out.write_bytes(b"{}\n")
    assert bm.main(["--check"]) == 1
    assert "differs from" in capsys.readouterr().out
    assert out.read_bytes() == b"{}\n", "a check writes nothing"


def test_main_reports_a_refusal_and_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    raw = _raw(tmp_path, monkeypatch)
    (raw / bm.SOURCES[1].name).write_bytes(b"not a zip")
    out = tmp_path / "basemap.json"
    monkeypatch.setattr(bm, "RAW", raw)
    monkeypatch.setattr(bm, "OUT", out)
    assert bm.main([]) == 1
    assert capsys.readouterr().err == (
        "basemap: cb_2025_us_county_500k.zip is not the pinned file (sha256 differs)\n"
    )
    assert not out.exists()


def test_the_committed_basemap_names_the_pinned_census_files() -> None:
    doc = json.loads((ROOT / "site" / "basemap.json").read_text(encoding="utf-8"))
    assert doc["version"] == bm.VERSION
    assert doc["credit"] == bm.CREDIT
    assert doc["bbox"] == list(bm.BBOX)
    assert doc["sources"] == [{"url": s.url, "sha256": s.sha256} for s in bm.SOURCES]
    assert all(s.url.startswith("https://www2.census.gov/geo/tiger/") for s in bm.SOURCES)
    assert (ROOT / "site" / "basemap.json").read_bytes() == bm.encode(doc)

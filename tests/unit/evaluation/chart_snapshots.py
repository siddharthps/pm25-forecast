"""The charts' snapshots (#80, D-095): each drawing's sha256 from the made-up fixtures.

A drawing is the same bytes on every run and on Windows and Linux alike (checked 2026-12-10), so
any change to a chart's look, a colour or a font size, changes its checksum. The file records
the matplotlib version the checksums were made with, so an upgrade fails with its own message.

After an intended change, refresh and commit the file, then look at the charts:
`uv run python -m tests.unit.evaluation.chart_snapshots --update`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import matplotlib

from airwatch.evaluation import draw
from tests.unit.evaluation.chart_fixtures import EDGE, FILLED, PENDING, fresh

SNAPSHOTS = Path(__file__).with_name("chart_snapshots.json")
TABLES = {"filled": FILLED, "pending": PENDING}


def fixture(key: str) -> tuple[str, dict[str, Any]]:
    """The chart name and made-up data behind snapshot `key`."""
    tag, label = key.split("/")
    if tag == "edge":
        name, build = EDGE[label]
        return name, build()
    return label, fresh(TABLES[tag], label)


def checksum(key: str) -> str:
    """The sha256 of fixture chart `key` (`filled/chart_models.json`, `edge/live-long`)."""
    name, data = fixture(key)
    return hashlib.sha256(draw.draw(name, data)).hexdigest()


def keys() -> list[str]:
    tables = [f"{tag}/{name}" for tag, table in TABLES.items() for name in table]
    return [*tables, *(f"edge/{label}" for label in EDGE)]


def stored_version() -> str:
    return str(json.loads(SNAPSHOTS.read_text(encoding="utf-8"))["matplotlib"])


def stored_charts() -> dict[str, str]:
    charts = json.loads(SNAPSHOTS.read_text(encoding="utf-8"))["charts"]
    return {str(key): str(value) for key, value in charts.items()}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--update", action="store_true", required=True)
    parser.parse_args(argv)
    data = {"matplotlib": matplotlib.__version__, "charts": {k: checksum(k) for k in keys()}}
    SNAPSHOTS.write_bytes((json.dumps(data, indent=2) + "\n").encode("utf-8"))
    print(f"wrote {SNAPSHOTS.name}")  # noqa: T201
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

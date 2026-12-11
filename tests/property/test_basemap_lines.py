"""The basemap builder's line rules (#296), on generated lines.

Simplifying keeps both ends, keeps points in order, and drops no point farther than the
tolerance from the line kept; cutting to a box keeps every segment that touches the box and
no other.
"""

import itertools
import math

from hypothesis import given
from hypothesis import strategies as st

from airwatch.devtools.basemap import clip_runs, simplify

COORD = st.floats(-10.0, 10.0, allow_nan=False, allow_infinity=False)
POINTS = st.lists(st.tuples(COORD, COORD), min_size=0, max_size=40, unique=True)
TOLERANCE = st.floats(0.0, 2.0, allow_nan=False)
BOX = (-3.0, -3.0, 3.0, 3.0)


def _to_segment(p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    if dx == 0 and dy == 0:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy)))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


@given(POINTS, TOLERANCE)
def test_simplify_keeps_the_ends_and_drops_nothing_beyond_the_tolerance(
    points: list[tuple[float, float]], tolerance: float
) -> None:
    kept = simplify(points, tolerance)
    if not points:
        assert kept == []
        return
    assert kept[0] == points[0]
    assert kept[-1] == points[-1]
    at = [points.index(p) for p in kept]
    assert at == sorted(at)
    for i, p in enumerate(points):
        j = max(k for k in range(len(kept)) if points.index(kept[k]) <= i)
        if j == len(kept) - 1:
            continue
        assert _to_segment(p, kept[j], kept[j + 1]) <= tolerance + 1e-9


def _inside(p: tuple[float, float]) -> bool:
    return BOX[0] <= p[0] <= BOX[2] and BOX[1] <= p[1] <= BOX[3]


@given(POINTS)
def test_clip_runs_keeps_exactly_the_segments_that_touch_the_box(
    points: list[tuple[float, float]],
) -> None:
    segments = {(a, b) for a, b in itertools.pairwise(points) if _inside(a) or _inside(b)}
    runs = clip_runs(points, BOX)
    kept = {(a, b) for run in runs for a, b in itertools.pairwise(run)}
    assert kept == segments
    assert all(len(run) >= 2 for run in runs)

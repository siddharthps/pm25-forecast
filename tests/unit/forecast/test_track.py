"""track.json: the live record against the three baselines (#279, T25b; D-044, D-092, D-097).

- Each scored day: chart 3's city means and MAE (one definition with `charts.live`), and each
  forecaster's MAE on the **common monitor-days**: those where the issued forecast,
  persistence, CAMS and climatology all have a value.
- The rolling MAE is pooled over the common monitor-days of the last 7 calendar days, a point
  only when each of the 7 has a score of the same forecaster and at least one common
  monitor-day, so it restarts when the forecaster changes.
- Rebuilt from the private records, scores and CAMS saves on each run; schema and secret scan
  first; written once per content.
"""

import json
import re
from datetime import date, timedelta
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from airwatch.forecast import track
from airwatch.forecast.publish import PublishRefusedError, check_public
from airwatch.forecast.record import encode, record_key, score_key
from airwatch.weather.cams_save import cams_key
from tests.unit.forecast.fakes import MemoryStore

A, B, C = "040130019", "040131003", "040131004"
TABLE = {A: [10.0] * 366, B: [20.0] * 366, C: [30.0] * 366}
FIRST = date(2026, 12, 1)


def day(i: int) -> str:
    return (FIRST + timedelta(days=i)).isoformat()


def rec(
    d: str, issued: dict[str, float], kept: dict[str, float] | None, method: str
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "forecast_date": d,
        "method": method,
        "forecasts": [{"site_id": s, "forecast_ug_m3": v} for s, v in issued.items()],
    }
    if kept is not None:
        out["persistence"] = {
            "forecasts": [{"site_id": s, "forecast_ug_m3": v} for s, v in kept.items()]
        }
    return out


def score(
    d: str, issued: dict[str, float], actual: dict[str, float], method: str
) -> dict[str, Any]:
    monitors: list[dict[str, Any]] = [
        {"site_id": s, "forecast_ug_m3": issued[s], "actual_ug_m3": a, "error_ug_m3": issued[s] - a}
        for s, a in actual.items()
    ]
    errors = [abs(issued[s] - a) for s, a in actual.items()]
    return {
        "forecast_date": d,
        "method": method,
        "monitors": monitors,
        "no_actual": [],
        "city": {
            "n_scored": len(monitors),
            "mae_ug_m3": sum(errors) / len(errors) if errors else None,
        },
    }


def cams(d: str, means: dict[str, float | None]) -> dict[str, Any]:
    return {"forecast_date": d, "monitors": {s: {"mean_ug_m3": v} for s, v in means.items()}}


class Days:
    """Inputs for `track.build`, one day at a time."""

    def __init__(self) -> None:
        self.scores: list[dict[str, Any]] = []
        self.records: dict[str, dict[str, Any]] = {}
        self.cams: dict[str, dict[str, Any]] = {}

    def add(  # noqa: PLR0913  (each argument is one input of the day)
        self,
        d: str,
        *,
        issued: dict[str, float],
        actual: dict[str, float],
        kept: dict[str, float] | None = None,
        cams_means: dict[str, float | None] | None = None,
        method: str = "tcn",
    ) -> "Days":
        self.records[d] = rec(d, issued, kept if kept is not None else issued, method)
        self.scores.append(score(d, issued, actual, method))
        if cams_means is not None:
            self.cams[d] = cams(d, cams_means)
        return self

    def build(self) -> dict[str, Any]:
        return track.build(self.scores, self.records, self.cams, TABLE)


def steady(days: Days, n: int, *, start: int = 0, method: str = "tcn") -> Days:
    """`n` days where A has every value: issued 12 (|2|), persistence 13 (|3|), CAMS 15 (|5|),
    climatology 10 (|0|), against an actual of 10."""
    for i in range(start, start + n):
        days.add(
            day(i),
            issued={A: 12.0},
            actual={A: 10.0},
            kept={A: 13.0},
            cams_means={A: 15.0},
            method=method,
        )
    return days


def test_a_days_baselines_are_scored_on_the_common_monitor_days() -> None:
    """A has all four; B has no CAMS mean (fewer than 24 hours); C has no actual."""
    days = Days().add(
        day(0),
        issued={A: 12.0, B: 25.0, C: 31.0},
        actual={A: 10.0, B: 21.0},
        kept={A: 13.0, B: 22.0, C: 30.0},
        cams_means={A: 16.0, B: None, C: 30.0},
    )
    out = days.build()["days"][0]
    assert out["common"] == 1
    assert out["mae_common"] == {"issued": 2.0, "persistence": 3.0, "cams": 6.0, "climatology": 0.0}


def test_a_day_without_a_cams_save_has_no_common_monitor_day() -> None:
    days = Days().add(day(0), issued={A: 12.0}, actual={A: 10.0})
    out = days.build()["days"][0]
    assert out["common"] == 0
    assert out["mae_common"] == {
        "issued": None,
        "persistence": None,
        "cams": None,
        "climatology": None,
    }


def test_a_monitor_off_the_climatology_table_is_left_out() -> None:
    other = "040134003"
    days = Days().add(
        day(0),
        issued={A: 12.0, other: 9.0},
        actual={A: 10.0, other: 1.0},
        cams_means={A: 10.0, other: 9.0},
    )
    assert days.build()["days"][0]["common"] == 1


def test_a_version_1_record_is_its_own_persistence() -> None:
    days = Days()
    days.add(day(0), issued={A: 12.0}, actual={A: 10.0}, cams_means={A: 10.0}, method="persistence")
    del days.records[day(0)]["persistence"]
    out = days.build()["days"][0]
    assert out["mae_common"]["persistence"] == out["mae_common"]["issued"] == 2.0


def test_each_day_carries_chart_3s_city_means_and_the_scores_own_mae() -> None:
    """The city means are over every scored monitor, not only the common ones (D-092)."""
    days = Days().add(
        day(0),
        issued={A: 12.0, B: 30.0},
        actual={A: 10.0, B: 20.0},
        cams_means={A: 11.0},
    )
    out = days.build()["days"][0]
    assert out | {"mae_common": None} == {
        "day": day(0),
        "method": "tcn",
        "monitors": 2,
        "forecast_mean": 21.0,
        "actual_mean": 15.0,
        "mae": 6.0,
        "common": 1,
        "mae_common": None,
    }


def test_the_city_day_is_chart_3s_definition() -> None:
    from airwatch.evaluation import charts  # noqa: PLC0415

    days = Days().add(day(0), issued={A: 12.0, B: 30.0}, actual={A: 10.0, B: 20.0})
    days.add(day(1), issued={A: 7.0}, actual={A: 9.5}, method="persistence")
    live = charts.live(days.scores, as_of=date.fromisoformat(day(1)))["days"]
    assert [track.city_day(s) for s in days.scores] == live


def test_days_are_oldest_first() -> None:
    days = steady(Days(), 3)
    days.scores.reverse()
    assert [d["day"] for d in days.build()["days"]] == [day(0), day(1), day(2)]


def test_a_full_window_gives_one_pooled_point() -> None:
    out = steady(Days(), 7).build()
    assert out["rolling"] == [
        {
            "day": day(6),
            "method": "tcn",
            "monitor_days": 7,
            "mae": {"issued": 2.0, "persistence": 3.0, "cams": 5.0, "climatology": 0.0},
        }
    ]


def test_six_days_give_no_point() -> None:
    assert steady(Days(), 6).build()["rolling"] == []


def test_the_rolling_mae_pools_monitor_days_never_averages_daily_maes() -> None:
    """Day 0 has two common monitor-days with |errors| 1 and 1; days 1 to 6 one each with 8.
    Pooled: (1 + 1 + 6 x 8) / 8 = 6.25. A mean of daily MAEs would give (1 + 6 x 8) / 7 = 7."""
    days = Days().add(
        day(0),
        issued={A: 11.0, B: 21.0},
        actual={A: 10.0, B: 20.0},
        cams_means={A: 10.0, B: 20.0},
    )
    for i in range(1, 7):
        days.add(day(i), issued={A: 18.0}, actual={A: 10.0}, cams_means={A: 10.0})
    point = days.build()["rolling"][0]
    assert point["monitor_days"] == 8
    assert point["mae"]["issued"] == 6.25


def test_a_day_with_no_score_breaks_the_window() -> None:
    days = steady(Days(), 6)
    steady(days, 7, start=7)
    assert [p["day"] for p in days.build()["rolling"]] == [day(13)]


def test_a_scored_day_with_no_common_monitor_day_breaks_the_window() -> None:
    days = steady(Days(), 3)
    days.add(day(3), issued={A: 12.0}, actual={A: 10.0})
    steady(days, 7, start=4)
    assert [p["day"] for p in days.build()["rolling"]] == [day(10)]


def test_the_window_restarts_when_the_forecaster_changes() -> None:
    days = steady(Days(), 4, method="persistence")
    steady(days, 8, start=4, method="tcn")
    rolling = days.build()["rolling"]
    assert [(p["day"], p["method"]) for p in rolling] == [(day(10), "tcn"), (day(11), "tcn")]


def test_public_values_are_rounded_to_2_decimals_after_pooling() -> None:
    days = Days()
    for i in range(7):
        days.add(day(i), issued={A: 10.0 + 1 / 3}, actual={A: 10.0}, cams_means={A: 10.0})
    out = days.build()
    assert out["days"][0]["mae_common"]["issued"] == 0.33
    assert out["rolling"][0]["mae"]["issued"] == 0.33
    assert out["days"][0]["forecast_mean"] == 10.33


@given(
    st.integers(min_value=0, max_value=12),
    st.lists(st.floats(min_value=0, max_value=60, allow_nan=False), min_size=14, max_size=14),
    st.floats(min_value=0, max_value=60, allow_nan=False),
)
def test_a_later_day_never_changes_an_earlier_value(
    cut: int, actuals: list[float], late: float
) -> None:
    """Adding or changing any day after the cut leaves every day and point up to it unchanged."""

    def series(values: list[float]) -> dict[str, Any]:
        days = Days()
        for i, a in enumerate(values):
            days.add(day(i), issued={A: 12.0}, actual={A: a}, kept={A: 13.0}, cams_means={A: 15.0})
        return days.build()

    def upto(out: dict[str, Any]) -> tuple[list[Any], list[Any]]:
        keep = [d for d in out["days"] if d["day"] <= day(cut)]
        return keep, [p for p in out["rolling"] if p["day"] <= day(cut)]

    changed = actuals[: cut + 1] + [late] * (len(actuals) - cut - 1)
    assert upto(series(actuals)) == upto(series(changed))
    assert upto(series(actuals)) == upto(series(actuals[: cut + 1]))


def test_the_payload_passes_its_schema_and_names_its_rules() -> None:
    out = steady(Days(), 7).build()
    check_public(out, "track")
    assert out["version"] == 1
    assert out["preliminary"] is True
    assert out["actual_source"] == "airnow"
    assert out["window_days"] == 7
    assert out["forecasters"] == ["issued", "persistence", "cams", "climatology"]


@pytest.mark.parametrize(
    ("change", "where"),
    [
        (lambda p: p.update(extra=1), "(top)"),
        (lambda p: p["days"][0].update(actual_ug_m3=1.0), "days/0"),
        (lambda p: p["days"][0]["mae_common"].update(model=1.0), "days/0/mae_common"),
        (lambda p: p["rolling"][0].update(sites=[A]), "rolling/0"),
        (lambda p: p["days"][0].update(method="ensemble"), "days/0/method"),
        (lambda p: p.update(version=2), "version"),
    ],
)
def test_the_schema_refuses_anything_off_the_list(change: Any, where: str) -> None:
    out = steady(Days(), 7).build()
    change(out)
    with pytest.raises(PublishRefusedError, match=f"^track schema: refused at {re.escape(where)}$"):
        check_public(out, "track")


def _private(days: Days) -> MemoryStore:
    private = MemoryStore()
    for d, r in days.records.items():
        private.put(record_key(date.fromisoformat(d)), encode(r))
    for s in days.scores:
        private.put(score_key(date.fromisoformat(s["forecast_date"])), json.dumps(s).encode())
    for d, c in days.cams.items():
        private.put(cams_key(date.fromisoformat(d)), json.dumps(c).encode())
    private.put("records/notes.txt", b"not a record")
    return private


def test_track_is_rebuilt_from_the_private_store_and_written_once_per_content() -> None:
    days = steady(Days(), 7)
    private, public = _private(days), MemoryStore()
    assert track.publish_track(public, private, table=TABLE) is True
    assert json.loads(public.objects[track.TRACK_KEY]) == days.build()
    assert track.publish_track(public, private, table=TABLE) is False


def test_a_recorded_day_not_yet_scored_is_not_in_track() -> None:
    days = steady(Days(), 2)
    private = _private(days)
    private.put(record_key(date.fromisoformat(day(2))), encode(rec(day(2), {A: 1.0}, None, "tcn")))
    public = MemoryStore()
    track.publish_track(public, private, table=TABLE)
    assert [d["day"] for d in json.loads(public.objects[track.TRACK_KEY])["days"]] == [
        day(0),
        day(1),
    ]


def test_a_refused_track_writes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    days = steady(Days(), 1)
    public = MemoryStore()
    monkeypatch.setattr(track, "build", lambda *_a, **_k: {"version": 1, "secret_key": "x"})
    with pytest.raises(PublishRefusedError, match="track schema"):
        track.publish_track(public, _private(days), table=TABLE)
    assert public.objects == {}


def test_the_committed_climatology_table_is_the_default() -> None:
    days = steady(Days(), 1)
    public = MemoryStore()
    track.publish_track(public, _private(days))
    assert json.loads(public.objects[track.TRACK_KEY])["days"][0]["day"] == day(0)


def test_a_score_from_before_233_names_no_method_and_was_persistence() -> None:
    """Scores written before #233 (2026-12-08) carry no `method`; every such real day was
    issued by persistence (17 of 17, checked 2026-12-10), as `score.py`'s own default says."""
    days = steady(Days(), 7, method="persistence")
    for s in days.scores:
        del s["method"]
    out = days.build()
    assert {d["method"] for d in out["days"]} == {"persistence"}
    assert [(p["day"], p["method"]) for p in out["rolling"]] == [(day(6), "persistence")]
    assert track.method_of(days.scores[0]) == "persistence"
    assert track.method_of({"method": "tcn"}) == "tcn"


def test_chart_3_reads_a_score_without_a_method_as_persistence() -> None:
    from airwatch.evaluation import charts  # noqa: PLC0415

    days = steady(Days(), 1, method="persistence")
    del days.scores[0]["method"]
    live = charts.live(days.scores, as_of=date.fromisoformat(day(0)))
    assert live["days"][0]["method"] == "persistence"

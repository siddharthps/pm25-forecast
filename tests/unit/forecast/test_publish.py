"""The public files (#14, T7): derived values only, AQI per EPA's TAD, checked before upload.

- `latest.json`: the city summary (the highest monitor, TAD p. 13) and every monitor, each with
  PM2.5 truncated to 1 decimal, its AQI, category and standard colour (aqi.py); "preliminary".
- `history.json`: every recorded day, newest first, rebuilt from the private records.
- Before any upload: a strict JSON schema (no field outside the list) and a secret scan.
"""

import json
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from airwatch.aqi import aqi_scale
from airwatch.evaluation.names import DESCRIPTIONS, describe, display
from airwatch.forecast.publish import (
    HISTORY_KEY,
    LATEST_KEY,
    PublishRefusedError,
    check_public,
    history_payload,
    public_payload,
    publish,
    publish_history,
)
from airwatch.forecast.record import encode, record_key
from airwatch.monitoring.score import score_key
from airwatch.observations.sites import SITE_COORDS
from tests.unit.forecast.fakes import MemoryStore

A, B, C = "040130019", "040131003", "040131004"


def record(day: str = "2026-11-21", **values: float) -> dict[str, Any]:
    vals = values or {"a": 8.4567, "b": 35.97}
    sites = dict(zip("abc", (A, B, C), strict=True))
    return {
        "forecast_date": day,
        "issued_at_utc": f"{_day_before(day)}T12:00:00+00:00",
        "method": "persistence",
        "forecasts": [
            {"site_id": sites[k], "forecast_ug_m3": v, "n_hours": 24} for k, v in vals.items()
        ],
        "no_forecast": [{"site_id": C, "n_hours": 12}] if "c" not in vals else [],
        "inputs": {"rows": 48},
    }


def _day_before(day: str) -> str:
    return (date.fromisoformat(day) - timedelta(days=1)).isoformat()


def test_the_latest_payload() -> None:
    payload = public_payload(record())
    assert payload.pop("aqi_scale") == aqi_scale()
    assert payload == {
        "version": 3,
        "forecast_date": "2026-11-21",
        "issued_at_utc": "2026-11-20T12:00:00+00:00",
        "method": "persistence",
        "forecaster": {
            "name": "persistence (tomorrow like the last full day)",
            "description": (
                "each monitor's forecast is its average PM2.5 over the last complete day, "
                "the standard baseline that better models must beat"
            ),
        },
        "preliminary": True,
        "aqi_source": "EPA-403/B-26-003 (May 2026)",
        "city": {
            "site_id": B,
            "site_name": "Mesa - Brooks Reservoir",
            "pm25_ug_m3": 35.9,
            "aqi": 102,
            "category": "Unhealthy for Sensitive Groups",
            "color": "#ff7e00",
            "text_color": "#000000",
            "lat": 33.41018,
            "lon": -111.86536,
        },
        "forecasts": [
            {
                "site_id": A,
                "site_name": "West Phoenix",
                "pm25_ug_m3": 8.4,
                "aqi": 47,
                "category": "Good",
                "color": "#00e400",
                "text_color": "#000000",
                "lat": 33.48378,
                "lon": -112.14256,
            },
            {
                "site_id": B,
                "site_name": "Mesa - Brooks Reservoir",
                "pm25_ug_m3": 35.9,
                "aqi": 102,
                "category": "Unhealthy for Sensitive Groups",
                "color": "#ff7e00",
                "text_color": "#000000",
                "lat": 33.41018,
                "lon": -111.86536,
            },
        ],
        "no_forecast": [
            {"site_id": C, "site_name": "North Phoenix", "lat": 33.56031, "lon": -112.06619}
        ],
    }


def test_the_city_is_the_highest_monitor() -> None:
    city = public_payload(record(a=60.0, b=12.0))["city"]
    assert (city["site_id"], city["aqi"], city["category"]) == (A, 154, "Unhealthy"), (
        "Equation 1: (200 - 151) / (125.4 - 55.5) * (60.0 - 55.5) + 151 = 154.15, so 154"
    )


def test_a_tie_for_highest_picks_the_first_site_id() -> None:
    assert public_payload(record(a=20.0, b=20.0))["city"]["site_id"] == A


def test_the_latest_payload_passes_its_own_schema() -> None:
    check_public(public_payload(record()), "latest")


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(lambda p: p.update(raw_rows=[1, 2]), id="an extra field"),
        pytest.param(lambda p: p["forecasts"][0].update(site_id="40130019"), id="a bad site id"),
        pytest.param(lambda p: p["city"].update(color="red"), id="a colour not from the table"),
        pytest.param(lambda p: p.update(preliminary=False), id="dropping the preliminary label"),
        pytest.param(lambda p: p["forecasts"][0].update(n_hours=24), id="a record-only field"),
        pytest.param(
            lambda p: p["aqi_scale"][2].update(color="orange"),
            id="a scale colour not from the table",
        ),
        pytest.param(lambda p: p["aqi_scale"].pop(), id="a scale missing a category"),
    ],
)
def test_the_schema_refuses_anything_off_the_list(change: Any) -> None:
    payload = public_payload(record())
    change(payload)
    with pytest.raises(PublishRefusedError, match="schema"):
        check_public(payload, "latest")


@pytest.mark.parametrize(
    "secret",
    [
        "AKIA" + "ABCDEFGHIJKLMNOP",
        "-----BEGIN " + "PRIVATE KEY-----",
        "aws_secret_access_key",
    ],
)
def test_the_secret_scan_refuses_secret_shapes(secret: str) -> None:
    payload = public_payload(record())
    payload["forecasts"][0]["site_name"] = secret
    with pytest.raises(PublishRefusedError, match="secret"):
        check_public(payload, "latest")


@pytest.mark.parametrize("method", ["tcn", "lstm"])
def test_a_model_record_publishes_its_forecast_and_keeps_the_rest_private(method: str) -> None:
    """D-084: the model a daily run can serve; persistence and the model block stay private."""
    model: dict[str, Any] = record() | {
        "version": 2,
        "method": method,
        "model": {"sha256": "0" * 64, "fallback": None},
        "persistence": {"forecasts": record()["forecasts"], "no_forecast": []},
    }
    model["forecasts"] = [
        {"site_id": f["site_id"], "forecast_ug_m3": f["forecast_ug_m3"], "padded_days": 1}
        for f in model["forecasts"]
    ]
    payload = public_payload(model)
    check_public(payload, "latest")
    assert payload["method"] == method
    assert payload["forecasts"] == public_payload(record())["forecasts"]
    assert {"model", "persistence"}.isdisjoint(payload)


@pytest.mark.parametrize("method", sorted(DESCRIPTIONS))
def test_the_payload_names_the_forecaster_that_issued_the_day(method: str) -> None:
    """#224: the page reads who spoke from the payload, from names.py, never fixed text."""
    payload = public_payload(record() | {"method": method})
    assert payload["forecaster"] == {"name": display(method), "description": describe(method)}
    check_public(payload, "latest")


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(lambda p: p.pop("forecaster"), id="no forecaster"),
        pytest.param(
            lambda p: p["forecaster"].update(name="a gradient-boosted model"), id="a name off it"
        ),
        pytest.param(
            lambda p: p["forecaster"].update(name=display("tcn")),
            id="another forecaster's name",
        ),
        pytest.param(
            lambda p: p["forecaster"].update(description=describe("tcn")),
            id="another forecaster's description",
        ),
        pytest.param(lambda p: p["forecaster"].update(key="tcn"), id="a field off the list"),
    ],
)
def test_the_schema_refuses_a_forecaster_that_did_not_issue_the_day(change: Any) -> None:
    payload = public_payload(record())
    change(payload)
    with pytest.raises(PublishRefusedError, match="schema"):
        check_public(payload, "latest")


def test_the_schema_lists_each_daily_forecaster_as_names_py_has_it() -> None:
    """The schema can't import names.py, so this keeps its copy equal to the one home."""
    schema = _latest_schema()
    assert schema["properties"]["method"]["enum"] == sorted(DESCRIPTIONS)
    pinned = {
        rule["if"]["properties"]["method"]["const"]: rule["then"]["properties"]["forecaster"]
        for rule in schema["allOf"]
    }
    assert pinned == {
        key: {
            "properties": {
                "name": {"const": display(key)},
                "description": {"const": describe(key)},
            }
        }
        for key in DESCRIPTIONS
    }


def _latest_schema() -> dict[str, Any]:
    root = Path(__file__).resolve().parents[3]
    path = root / "src" / "airwatch" / "forecast" / "schemas" / "latest.schema.json"
    schema: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return schema


def test_publish_refuses_before_writing_anything() -> None:
    bad = record() | {"method": "ensemble"}
    store = MemoryStore()
    with pytest.raises(PublishRefusedError, match="schema"):
        publish(store, bad)
    assert store.objects == {}


def test_history_is_every_record_newest_first() -> None:
    days = [record("2026-11-20", a=5.0, b=6.0), record("2026-11-21"), record("2026-11-19", a=9.0)]
    hist = history_payload(days)
    assert [d["forecast_date"] for d in hist["days"]] == ["2026-11-21", "2026-11-20", "2026-11-19"]
    assert hist["days"][0]["city"]["aqi"] == 102
    assert set(hist["days"][0]["forecasts"][0]) == {"site_id", "pm25_ug_m3", "aqi", "category"}
    check_public(hist, "history")


def test_history_is_rebuilt_from_the_private_records_and_never_rewritten_unchanged() -> None:
    private, public = MemoryStore(), MemoryStore()
    for r in (record("2026-11-20", a=5.0, b=6.0), record("2026-11-21")):
        private.put(record_key(date.fromisoformat(r["forecast_date"])), encode(r))
    private.put("records/notes.txt", b"not a record")
    assert publish_history(public, private) is True
    hist = json.loads(public.objects[HISTORY_KEY])
    assert [d["forecast_date"] for d in hist["days"]] == ["2026-11-21", "2026-11-20"]
    assert publish_history(public, private) is False


def test_latest_is_written_once_per_content() -> None:
    store = MemoryStore()
    assert publish(store, record()) is True
    assert publish(store, record()) is False
    check_public(json.loads(store.objects[LATEST_KEY]), "latest")


def _score(day: str = "2026-11-21") -> dict[str, Any]:
    return {
        "forecast_date": day,
        "scored_at_utc": "2026-11-23T12:00:00+00:00",
        "actual_source": "airnow",
        "city_tz": "America/Phoenix",
        "monitors": [
            {
                "site_id": A,
                "forecast_ug_m3": 8.4567,
                "actual_ug_m3": 7.6789,
                "error_ug_m3": 0.7778,
                "abs_error_ug_m3": 0.7778,
                "n_hours": 24,
            },
            {
                "site_id": B,
                "forecast_ug_m3": 35.97,
                "actual_ug_m3": 38.0,
                "error_ug_m3": -2.03,
                "abs_error_ug_m3": 2.03,
                "n_hours": 23,
            },
        ],
        "no_actual": [],
        "city": {"n_scored": 2, "mae_ug_m3": 1.4039, "bias_ug_m3": -0.6261},
    }


def test_a_scored_day_carries_its_actuals_and_errors() -> None:
    hist = history_payload([record(), record("2026-11-20", a=5.0, b=6.0)], {"2026-11-21": _score()})
    scored, unscored = hist["days"]
    assert "score" not in unscored
    assert scored["score"] == {
        "mae_ug_m3": 1.4,
        "bias_ug_m3": -0.63,
        "n_scored": 2,
        "monitors": [
            {"site_id": A, "actual_ug_m3": 7.6, "aqi": 42, "category": "Good", "error_ug_m3": 0.78},
            {
                "site_id": B,
                "actual_ug_m3": 38.0,
                "aqi": 107,
                "category": "Unhealthy for Sensitive Groups",
                "error_ug_m3": -2.03,
            },
        ],
        "no_actual": [],
    }
    check_public(hist, "history")


def test_a_day_with_no_valid_actual_publishes_a_null_mae() -> None:
    empty = _score() | {
        "monitors": [],
        "no_actual": [{"site_id": A, "n_hours": 3}, {"site_id": B, "n_hours": 0}],
        "city": {"n_scored": 0, "mae_ug_m3": None, "bias_ug_m3": None},
    }
    hist = history_payload([record()], {"2026-11-21": empty})
    assert hist["days"][0]["score"]["mae_ug_m3"] is None
    assert hist["days"][0]["score"]["no_actual"] == [{"site_id": A}, {"site_id": B}]
    check_public(hist, "history")


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(lambda s: s["monitors"][0].update(n_hours=24), id="a private field"),
        pytest.param(lambda s: s.update(scored_by="me"), id="an extra field"),
        pytest.param(lambda s: s.update(n_scored=-1), id="a negative count"),
        pytest.param(lambda s: s["monitors"][0].update(site_id="1"), id="a bad site id"),
    ],
)
def test_the_history_schema_refuses_a_score_off_the_list(change: Any) -> None:
    hist = history_payload([record()], {"2026-11-21": _score()})
    change(hist["days"][0]["score"])
    with pytest.raises(PublishRefusedError, match="schema"):
        check_public(hist, "history")


def test_history_picks_up_the_private_scores() -> None:
    private, public = MemoryStore(), MemoryStore()
    for r in (record("2026-11-20", a=5.0, b=6.0), record("2026-11-21")):
        private.put(record_key(date.fromisoformat(r["forecast_date"])), encode(r))
    private.put(score_key(date(2026, 11, 21)), json.dumps(_score()).encode())
    private.put("reports/scores/notes.txt", b"not a score")
    assert publish_history(public, private) is True
    days = json.loads(public.objects[HISTORY_KEY])["days"]
    assert [("score" in d) for d in days] == [True, False]


def test_a_new_version_of_the_same_day_replaces_latest() -> None:
    """Killed mutmut survivor (#112): only an older day is refused; the same day may change."""
    store = MemoryStore()
    assert publish(store, record(a=8.0, b=9.0)) is True
    assert publish(store, record(a=8.0, b=12.0)) is True
    assert json.loads(store.objects[LATEST_KEY]) == public_payload(record(a=8.0, b=12.0))


def test_an_older_day_never_replaces_latest() -> None:
    store = MemoryStore()
    publish(store, record("2026-11-22"))
    before = store.objects[LATEST_KEY]
    assert publish(store, record("2026-11-21")) is False
    assert store.objects[LATEST_KEY] == before


def test_public_files_are_byte_stable() -> None:
    store = MemoryStore()
    publish(store, record())
    raw = store.objects[LATEST_KEY]
    assert raw == (json.dumps(json.loads(raw), indent=2, sort_keys=True) + "\n").encode()


@pytest.mark.parametrize(
    ("change", "where"),
    [
        (lambda p: p.pop("forecast_date"), "(top)"),
        (lambda p: p["forecasts"][0].update(site_id=123), "forecasts/0/site_id"),
    ],
    ids=["missing key", "nested field"],
)
def test_a_refusal_names_where_the_schema_failed(change: Any, where: str) -> None:
    payload = public_payload(record())
    change(payload)
    with pytest.raises(
        PublishRefusedError, match=f"^latest schema: refused at {re.escape(where)}$"
    ):
        check_public(payload, "latest")


def test_persistences_score_and_the_method_never_go_public() -> None:
    """#233: the private score gains `method` and `persistence`; history.json is unchanged."""
    kept = {"monitors": [{"site_id": A, "forecast_ug_m3": 9.0, "abs_error_ug_m3": 1.3}]}
    plain = history_payload([record()], {"2026-11-21": _score()})
    richer = history_payload(
        [record()], {"2026-11-21": _score() | {"method": "tcn", "persistence": kept}}
    )
    assert richer == plain


def test_every_monitor_on_latest_carries_its_place_from_sites_py() -> None:
    """D-097: the map needs each monitor's place, forecast or not; one home, sites.py."""
    payload = public_payload(record())
    for m in [payload["city"], *payload["forecasts"], *payload["no_forecast"]]:
        assert (m["lat"], m["lon"]) == SITE_COORDS[m["site_id"]], m["site_id"]


@pytest.mark.parametrize(
    ("change", "where"),
    [
        (lambda p: p["forecasts"][0].pop("lat"), "forecasts/0"),
        (lambda p: p["no_forecast"][0].pop("lon"), "no_forecast/0"),
        (lambda p: p["city"].update(lat=95.0), "city/lat"),
        (lambda p: p["forecasts"][0].update(lon=-200.0), "forecasts/0/lon"),
        (lambda p: p.update(version=2), "version"),
    ],
)
def test_latest_version_3_requires_every_place(change: Any, where: str) -> None:
    payload = public_payload(record())
    change(payload)
    with pytest.raises(
        PublishRefusedError, match=f"^latest schema: refused at {re.escape(where)}$"
    ):
        check_public(payload, "latest")


def test_history_stays_version_2_without_places() -> None:
    hist = history_payload([record()])
    assert hist["version"] == 2
    assert "lat" not in hist["days"][0]["city"]
    assert "lat" not in hist["days"][0]["forecasts"][0]

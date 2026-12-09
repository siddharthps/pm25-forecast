"""The weekly Prefect flow is a thin wrapper: it passes its inputs to the job and nothing else."""

import logging
from datetime import UTC, date, datetime
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

RUN = "0f8c2a5e-6a3b-4b9e-9a51-3d2f0c7e1b44"
SCHEDULED = datetime(2026, 12, 14, 13, tzinfo=UTC)


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch, drift_flow: ModuleType) -> list[dict[str, Any]]:
    seen: list[dict[str, Any]] = []

    def job(settings: Any, **kwargs: Any) -> Any:
        seen.append({"settings": settings, **kwargs})
        return SimpleNamespace(weekly=SimpleNamespace(summary={"status": "scored"}))

    monkeypatch.setattr(drift_flow, "drift_job", job)
    monkeypatch.setattr(
        drift_flow, "flow_run", SimpleNamespace(id=RUN, scheduled_start_time=SCHEDULED)
    )
    monkeypatch.setattr(drift_flow, "get_settings", lambda: "settings")
    return seen


def test_the_flow_is_named_for_the_deployment(drift_flow: ModuleType) -> None:
    assert drift_flow.weekly_drift.name == "weekly-drift"


def test_a_run_is_a_dry_run_unless_told_to_publish(
    calls: list[dict[str, Any]], drift_flow: ModuleType
) -> None:
    assert drift_flow.weekly_drift.fn() == "scored"
    assert calls == [
        {
            "settings": "settings",
            "run_id": RUN,
            "scheduled_start": SCHEDULED,
            "publish": False,
            "run_day": None,
        }
    ]


def test_publish_and_run_day_pass_straight_through(
    calls: list[dict[str, Any]], drift_flow: ModuleType
) -> None:
    drift_flow.weekly_drift.fn(publish=True, run_day=date(2026, 12, 7))
    assert (calls[0]["publish"], calls[0]["run_day"]) == (True, date(2026, 12, 7))


def test_the_flow_has_no_retries_of_its_own(drift_flow: ModuleType) -> None:
    assert drift_flow.weekly_drift.retries in (0, None)


@pytest.mark.usefixtures("calls")
def test_our_info_logs_reach_prefect(
    monkeypatch: pytest.MonkeyPatch, drift_flow: ModuleType
) -> None:
    logger = logging.getLogger("airwatch")
    monkeypatch.setattr(logger, "level", logging.NOTSET)
    drift_flow.weekly_drift.fn()
    assert logger.level == logging.INFO

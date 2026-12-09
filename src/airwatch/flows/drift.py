"""The weekly Prefect flow: a thin wrapper around `airwatch.monitoring.drift_job` (D-088).

No logic lives here (SPEC § Structure). The flow reads the settings, takes its run ID and
scheduled start from Prefect, and passes them on. It defaults to a dry run: only the
deployment's Monday schedule passes `publish=True` (`prefect.yaml`). No retries: a rerun on
the owner's word finishes a failed week, since every step is written once. Prefect sets no level
on `airwatch`, so the flow sets INFO, as the daily flow does (#68).
"""

import logging
from datetime import date

from prefect import flow
from prefect.runtime import flow_run

from airwatch.config import get_settings
from airwatch.monitoring.drift_job import drift_job

__all__ = ["weekly_drift"]


@flow(name="weekly-drift", retries=0)
def weekly_drift(publish: bool = False, run_day: date | None = None) -> str:
    """Check the week's inputs for drift (a dry run unless `publish`) and file the minutes."""
    logging.getLogger("airwatch").setLevel(logging.INFO)
    outcome = drift_job(
        get_settings(),
        run_id=str(flow_run.id),
        scheduled_start=flow_run.scheduled_start_time,
        publish=publish,
        run_day=run_day,
    )
    status: str = outcome.weekly.summary["status"]
    return status

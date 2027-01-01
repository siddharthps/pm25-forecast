# pm25-forecast

AirWatch: live next-day PM2.5 forecasts for the Phoenix metro area, with an honest public track
record.

**Live page:** <https://siddharthps.github.io/pm25-forecast/>

> Draft: the test result, read once at the research freeze, and the live results up to
> 2026-12-23 are both in the write-up. The
> [issues](https://github.com/siddharthps/pm25-forecast/issues) hold the plan.

## What it is

- Every morning at 06:00 Chicago time, a scheduled job forecasts tomorrow's average level of
  fine particles (PM2.5) at the Phoenix-area air monitors that passed a data check, and
  publishes it to the live page.
- Each forecast is saved before it goes public, and scored against the day's readings once
  they are in. A backup check starts the job if a morning is missed, and the job can't act
  twice on one day.
- The model was chosen by a rule fixed before any result, on a split by time, and was tested
  once, at the freeze, on a year it never saw. The write-up reports it against simple
  baselines and a physics forecast, whatever the result.

## Read on

The write-up starts at the [bottom line](docs/index.md): how good the forecast is, and how far
to trust it. Its chapters cover the forecast, the data, the models, the live record, how the
daily job runs, and its limits.

## Development

The commands for checks, docs, data and infrastructure are in [DEVELOPMENT.md](DEVELOPMENT.md).
Decisions and their reasons are in [notes/DECISIONS.md](notes/DECISIONS.md).

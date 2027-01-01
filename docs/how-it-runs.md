# How it runs: one forecast a day, acted on once

!!! note "Draft"
    The system as built, with the watchdog drill's outcome.

## The answer

**The daily job.** A Prefect Cloud schedule starts the flow at 06:00 Chicago time. In order, it:

1. builds the day's feature rows with the training code and keeps them once;
2. fetches AirNow, validates it, and stops on a hard finding before anything is written;
3. forecasts D+1 with the promoted model, persistence beside it; if its inputs are
   missing or its forecast fails, persistence is issued instead, the record says why, and the
   run ends as failed;
4. **records** the forecast in the private bucket with a create-only write, keyed by the
   target day, so a second run can't write a second record;
5. only then **publishes** derived JSON to the public bucket;
6. scores each day against AirNow on the second morning after it, once its files have settled;
7. saves CAMS's forecast as issued, beside the record.

"Done" is that record in the private bucket, never a local file or Prefect's own run state.

**The watchdog.** An AWS EventBridge schedule starts a small Lambda twice each
morning. At the first check, a missing record triggers an email and the Prefect
deployment through its API, with an idempotency key for the day, so a repeated call returns the
same run; at the second,
a still-missing record sends an email. It also relays flag files: each flag gets an
email, and a drift or retrain flag a GitHub issue, at most once: an attempt marker is written
before each action and a done marker after, and a retry first looks for an existing issue.

**From training to the forecast.** Training runs on the author's PC, logged in
MLflow, whose store is backed up to a versioned prefix of the private bucket. The headline's
final model is made by the recipe CV scored, run as one more fold for 2025: tuned on the years
just before it, refitted on all development rows, with no 2025 row read. A pointer,
`models/production.json`, names the model file and its checksum. Only a deliberate
`promote --apply` changes it, and the daily run refuses a file whose checksum doesn't match.

**Monitoring.** Scores update the public track record daily. A weekly run of its own
compares recent inputs with the training data using Evidently, with thresholds set once from
2009–2024; the full report stays private and a verdict goes public. The
retrain rule compares the model's rolling MAE with persistence's on the days the model issued,
over the last {{ results.design.retrain_window_days }} days, and raises a flag once the model
is worse on {{ results.design.retrain_run_days }} compared days in a row. A flag never fails
the forecast; retraining stays a decision a person makes.

**The public page.** A static page on GitHub Pages reads the public JSON. Its
AQI follows EPA's technical document, with the area's value at its highest monitor. AirNow
values are labelled preliminary, and the agencies, AirNow, Open-Meteo and CAMS are credited.

**Infrastructure.** AWS resources are in Terraform, except the budget, the stored keys and the
bucket for Terraform's state, made by hand. Tests of the plan run in CI. The private
bucket blocks all public access. The public one serves objects to anyone but lists them to no
one, and the pipeline may only put JSON there and list it. The pipeline holds no AWS key:
Prefect's identity token is exchanged for a role valid for an hour at most.

### The watchdog drill

On 2026-12-23 the schedule was paused on purpose, so no run started at 06:00. At 08:00 Chicago
time the watchdog found no record for 2026-12-24, started the run itself and emailed that it
had. That run recorded and published the forecast within minutes. At 09:00 the watchdog found
the record and sent nothing. The private bucket, which keeps every version of a file, holds
exactly one record for that day.

## How we know

- **At most once is tested at every step.** The record's create-only write was verified on
  Amazon's real storage service. Tests fail each step in turn (a crash after the record, a
  lost publish, a retry) and check that a day never gets a second record or a second publish.
  The watchdog's tests use a fake clock and a fake Prefect API.
- **Property tests guard the rules that must never break.** On generated data: no input
  published at or after the issue time changes a feature or a forecast; shuffling
  other monitors or dates can't change one monitor's result; every timestamp agrees with a
  simple reference across daylight saving changes.
- **Mutation testing.** mutmut changes the code of every module that
  holds such a rule (leakage, at most once, validation, scoring, the watchdog) and checks that
  some test fails. Each surviving change is killed by a new test or explained. The whole list
  was sorted once; since then, each change runs the modules it touched.
- **Untested only when it is pure wiring.** Code left without tests is limited to
  wiring a real service, with the reason written beside it; any rule inside it, such as a
  manual run being a dry run, has a test.
- **The dependency files are checked.** The daily job installs only its own pinned
  requirements, exported from the lock file and compared in CI: the model's runtime, but
  not MLflow or Evidently.

## How far to trust it

- **One scheduler, one backup.** Prefect's schedule can miss a morning; the watchdog covers
  it, but if its retry fails too, the day gets an email, not a forecast.
- **A free plan.** The job runs within Prefect's free managed minutes and a small AWS budget
  with a billing alarm. A change to the free plan would mean moving the work pool.
- **One person.** [Limits](limits.md) lists what a team running it would add.

## Where to look next

- [The live record](live.md): what the daily job has scored.
- [Limits and next steps](limits.md): what this design doesn't cover.

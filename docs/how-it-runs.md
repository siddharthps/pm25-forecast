# How it runs: one forecast a day, acted on once

!!! note "Draft"
    The system as built. The watchdog drill's outcome fills in after the drill (#35).

## The answer

**The daily job.** A Prefect Cloud schedule starts the flow at 06:00 Chicago time on a free
managed work pool (D-011, D-019, D-040). In order, it:

1. builds the day's feature rows with the training code and keeps them once (D-083);
2. fetches AirNow, validates it, and stops on a hard finding before anything is written;
3. forecasts D+1 with the promoted model, persistence beside it (D-084);
4. **records** the forecast in the private bucket with a create-only write, keyed by the
   target day, so a second run can't write a second record (D-011);
5. only then **publishes** derived JSON to the public bucket (D-012, D-028);
6. scores each day against AirNow on the second morning after it, once its files have settled
   (D-042);
7. saves CAMS's forecast as issued, beside the record.

"Done" is that record in the private bucket, never a local file or Prefect's own run state.

**The watchdog (D-041).** An AWS EventBridge schedule starts a small Lambda twice each
morning. At the first check, a missing record triggers the Prefect deployment through its API,
with an idempotency key for the day, so a repeated call returns the same run; at the second,
a still-missing record sends an email. It also relays flag files (D-089): each flag gets an
email, and a drift or retrain flag a GitHub issue, at most once, since a done marker is
written before each action and any existing issue is looked up first.

**From training to the forecast (D-066, D-082).** Training runs on the author's PC, logged in
MLflow, whose store is backed up to a versioned prefix of the private bucket. The headline's
final model is made by the recipe CV scored, run as one more fold for 2025: tuned on the years
just before it, refitted on all development rows, with no 2025 row read. A pointer,
`models/production.json`, names the model file and its checksum. Only a deliberate
`promote --apply` changes it, and the daily run refuses a file whose checksum doesn't match.

**Monitoring (D-013).** Scores update the public track record daily. A weekly run of its own
compares recent inputs with the training data using Evidently, with thresholds set once from
2009–2024 (D-086); the full report stays private and a verdict goes public (D-088). The
retrain rule compares the model's rolling MAE with persistence's on the days the model issued
(D-087). A flag never fails the forecast; retraining stays a decision a person makes.

**The public page (D-025, D-036).** A static page on GitHub Pages reads the public JSON. Its
AQI follows EPA's technical document, with the area's value at its highest monitor. AirNow
values are labelled preliminary, and the agencies, AirNow, Open-Meteo and CAMS are credited.
A deploy needed a gate, opened at go-live.

**Infrastructure (D-018, D-024, D-040, D-100).** Every AWS resource is in Terraform, with
remote state in a versioned private bucket and tests that run on each plan. The private
bucket blocks all public access. The public one serves objects to anyone but lists them to no
one, and the pipeline may only put JSON there and list it. The pipeline holds no AWS key:
Prefect's identity token is exchanged for a role valid for an hour at most.

### The watchdog drill

On 2026-12-23 the schedule is paused for a day, and the watchdog must start the run itself
or email (#35). *(The outcome fills in after the drill.)*

## How we know

- **At most once is tested at every step.** The record's create-only write was verified on
  Amazon's real storage service. Tests fail each step in turn (a crash after the record, a
  lost publish, a retry) and check that a day never gets a second record or a second publish.
  The watchdog's tests use a fake clock and a fake Prefect API.
- **Property tests guard the rules that must never break.** On generated data: no input
  published at or after the issue time changes a feature or a forecast; shuffling
  other monitors or dates can't change one monitor's result; every timestamp agrees with a
  simple reference across daylight saving changes.
- **Mutation testing (D-048, D-059, D-111).** mutmut changes the code of every module that
  holds such a rule (leakage, at most once, validation, scoring, the watchdog) and checks that
  some test fails. Each surviving change is killed by a new test or explained. The whole list
  was sorted once; since then, each change runs the modules it touched.
- **Untested only when it is pure wiring (D-110).** Code left without tests is limited to
  wiring a real service, with the reason written beside it; any rule inside it, such as a
  manual run being a dry run, has a test.
- **The dependency files are checked.** The daily job installs only its own pinned
  requirements, exported from the lock file and compared in CI: the model's runtime, but
  not MLflow or Evidently (D-040).

## How far to trust it

- **One scheduler, one backup.** Prefect's schedule can miss a morning; the watchdog covers
  it, but if its retry fails too, the day gets an email, not a forecast.
- **A free plan.** The job runs within Prefect's free managed minutes and a small AWS budget
  with a billing alarm (D-011). A change to the free plan would mean moving the work pool.
- **One person.** [Limits](limits.md) lists what a team running it would add.

## Where to look next

- [The live record](live.md): what the daily job has scored.
- [Limits and next steps](limits.md): what this design doesn't cover.

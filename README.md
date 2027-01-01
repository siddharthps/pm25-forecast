# AirWatch: tomorrow's PM2.5 in Phoenix, forecast every morning

[![CI](https://github.com/siddharthps/pm25-forecast/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/siddharthps/pm25-forecast/actions/workflows/ci.yml)

Every morning at 06:00 Chicago time, AirWatch forecasts the next day's average level of fine
particles (PM2.5) at the Phoenix-area air monitors that passed a data check. It saves each
forecast before the day happens, publishes it, and scores it once the readings are in. No one
has to press a button.

**[See today's forecast](https://siddharthps.github.io/pm25-forecast/)** ·
**[Read the write-up](docs/index.md)** ·
**[Every decision and its why](notes/DECISIONS.md)**

> This is an experimental model forecast, not an official air quality forecast. For official
> forecasts and health advisories, see [AirNow.gov](https://www.airnow.gov/).
>
> The built report isn't published yet. On GitHub, its pages show `{{ … }}` where the built
> site puts numbers; the figures on this page are filled in.

**Contents:** [Does it work?](#does-it-work) ·
[Why the scores can be trusted](#why-the-scores-can-be-trusted) ·
[How a forecast is made](#how-a-forecast-is-made) ·
[The data](#the-data) ·
[The models](#the-models) ·
[Running every day, unattended](#running-every-day-unattended) ·
[How it's tested](#how-its-tested) ·
[Limits](#limits) ·
[The tools](#the-tools) ·
[Run it yourself](#run-it-yourself) ·
[Find your way around](#find-your-way-around) ·
[Data and credits](#data-and-credits)

## Does it work?

It was compared with the simple guesses any useful forecast has to beat:

- **Persistence:** tomorrow will be like the last complete day.
- **Climatology:** tomorrow will be like the usual level for that date at that monitor.
- **CAMS:** the global, physics-based forecast from Europe's Copernicus programme.

The score is the **mean absolute error (MAE)**: how far off the forecasts were on average, in
µg/m³. Lower is better. The **gap** is the other forecaster's MAE minus AirWatch's, so a positive
gap means AirWatch was closer.

### On a year it had never seen

All of 2025 was set aside while the model was built, and read once at the end.

<!-- results:test -->

The TCN's MAE on 2025: **2.48 µg/m³**.

| Compared with | Its MAE | Gap | 95% interval | Verdict |
| --- | --- | --- | --- | --- |
| Persistence | 3.81 | 1.33 | 0.70 to 2.31 | better |
| Climatology | 3.16 | 0.68 | 0.36 to 1.09 | better |
| CAMS | 5.61 | 3.13 | 2.74 to 3.53 | better |

<!-- /results -->

The verdict is "better" only when the whole interval is above zero. That rule was written down
before any result.

**It is not an alarm.** On the worst days it caught more than any baseline did, and still missed
more than it caught:

<!-- results:bad_air -->

Of 20 monitor-days in 2025 rated "Unhealthy for Sensitive Groups" or worse, the TCN called 9
(Persistence 1, Climatology 0, CAMS 0).

<!-- /results -->

### Live, on days that hadn't happened yet

<!-- results:live -->

The TCN's live MAE from 2026-12-10 to 2026-12-23 (14 days): **2.96 µg/m³**.

| Compared with | Its MAE | Gap | 95% interval | Verdict |
| --- | --- | --- | --- | --- |
| Persistence | 4.99 | 2.03 | 0.84 to 3.20 | better |
| Climatology | 4.96 | 2.00 | 0.85 to 3.17 | better |
| CAMS | 5.38 | 2.42 | 1.78 to 3.05 | better |

<!-- /results -->

This is a short stretch of one December, so the 2025 test is the stronger evidence. The
[live page](https://siddharthps.github.io/pm25-forecast/) has the numbers since.

## Why the scores can be trusted

A forecasting project can look good for bad reasons. These are the usual ones, and what stops
each here.

| How a score gets flattered | What this project does |
| --- | --- |
| The model sees the future: a random split puts later days in training | Every split is by time. Each validation year is scored by a model trained only on the days before it, with a gap day between |
| An input wasn't available yet at forecast time | The daily run drops anything published at or after 06:00, and the 2025 test uses the weather as it was forecast at the time, not as it turned out. Property tests try to break the rule |
| The test set is used to choose | The model was chosen by cross-validation alone. The script that reads 2025 leaves a write-once marker in cloud storage and refuses to run again |
| The comparison is picked after seeing it | The models, the metric, the baselines and the rule for choosing were written down before the first result |
| Luck is reported as skill | Each comparison has an interval that keeps neighbouring days together, and a verdict decided by rule |
| A forecast is improved after the fact | Each one is saved before its day with a write that can't replace an earlier one |

The model is also trained on *measured* weather but has to forecast with *predicted* weather. The
test and the live scores use predicted weather, so they already pay that cost.

## How a forecast is made

```mermaid
flowchart LR
    subgraph sources [Sources]
        AQS[EPA AQS<br/>checked history]
        ERA[ERA5<br/>past weather]
        AIR[EPA AirNow<br/>live hourly readings]
        GFS[NOAA GFS<br/>weather forecast]
        CAMS[CAMS<br/>physics forecast]
    end

    subgraph training [Training, on a PC]
        CV[Cross-validation<br/>and model choice]
        ML[(MLflow<br/>logbook)]
    end

    subgraph daily [Every morning, Prefect Cloud]
        CHECK[Check the data]
        FC[Forecast]
        SCORE[Score past days]
    end

    PRIV[(Private S3<br/>records, models)]
    PUB[(Public S3<br/>derived JSON)]
    PAGE[GitHub Pages<br/>live page]
    DOG[AWS Lambda<br/>watchdog]

    AQS --> CV
    ERA --> CV
    CV --> ML
    CV -- promoted by hand --> PRIV
    AIR --> CHECK --> FC
    GFS --> FC
    PRIV -- model --> FC
    FC -- record first --> PRIV
    FC -- then publish --> PUB --> PAGE
    AIR --> SCORE
    PRIV -- saved forecast --> SCORE --> PUB
    CAMS -- saved as issued --> PRIV
    DOG -- is this morning's record there? --> PRIV
    DOG -. if not, start the run .-> daily
```

On day D, the daily job:

1. **Builds the inputs** with the same code that built the training table, and keeps them, so
   training and serving can't drift apart unnoticed.
2. **Checks the readings.** A serious fault stops the run before anything is saved.
3. **Forecasts D+1** with the promoted model. If its inputs are missing or its forecast fails,
   persistence is issued instead, the record says why, and the run is marked as failed.
4. **Saves the record,** create-only, in the private bucket. This is what "done" means.
5. **Publishes** small derived files to the public bucket, which the page reads.
6. **Scores** the forecasts whose readings have settled, on the second morning after each day.
7. **Saves CAMS's forecast** as it stood that morning, so the live comparison uses what was there
   at the time.

## The data

| Source | What it gives | Used for |
| --- | --- | --- |
| EPA Air Quality System (AQS) | Checked hourly PM2.5 from 2009 on, filed up to a quarter late | Training, cross-validation and the 2025 test |
| EPA AirNow | The same monitors, hour by hour, provisional | Live inputs and live scores |
| ERA5, through Open-Meteo | The weather as it was | Training |
| NOAA GFS, through Open-Meteo | The weather as it was predicted | The test and live forecasts |
| CAMS, through Open-Meteo | A physics-based PM2.5 forecast | A baseline only, never an input |

**The city was chosen by a data check,** not by results. Chicago, Salt Lake City, Los Angeles and
Phoenix were scored on coverage alone, against rules fixed before their data was fetched. Only
Phoenix passed them all.

**Each source is checked for whole types of problem:** duplicated hours, impossible values,
gaps, readings from the wrong place, a site ID reused for another site, wrong dates and wrong
units. One early lesson is now a rule: raw data is kept as received, because a guessed upper limit
once stopped a download on a real reading, most likely New Year's fireworks.

More in [the data](docs/data.md).

## The models

<!-- results:design -->

| At a glance | |
| --- | --- |
| Monitors forecast | 10 |
| Inputs per forecast | 21 |
| Hourly EPA readings checked | 1,217,348 |
| Model variants compared | 6 |
| Settings tried across them | 105 |
| Cross-validation years | 2019 to 2024 |
| Baselines to beat | 3 |

<!-- /results -->

One model covers all the monitors. Its inputs are each monitor's recent PM2.5, tomorrow's
weather, the calendar (season, day of the week, fireworks days) and which monitor it is.

The candidates run from a straight-line model to neural networks. Each was tuned only on years
before the one it was scored on:

<!-- results:models -->

| Forecaster | Mean CV MAE (µg/m³) | Skill vs persistence |
| --- | --- | --- |
| Ridge | 2.71 | 0.21 |
| Random forest | 2.48 | 0.28 |
| XGBoost | 2.36 | 0.32 |
| LightGBM | 2.36 | 0.32 |
| LSTM | 2.31 | 0.33 |
| **TCN** (chosen) | 2.31 | 0.33 |
| Persistence (baseline) | 3.45 | |
| Climatology (baseline) | 3.20 | |

<!-- /results -->

CAMS isn't in this table because its history starts in 2022; on the years it covers, it is
compared on [the models page](docs/models.md).

**The choice was a rule, not a judgement.** The lowest mean error wins, unless a simpler model
ties it within the noise of their year-by-year difference. The LSTM's score is the same at this
precision, and neither network counts as simpler, so the lower unrounded mean decided. The winner
is a **temporal convolutional network (TCN)**: it reads a window of past days through filters that
only look backwards. Its lead over the boosted trees was small, and it is heavier to run. The rule
put no price on that, a gap to fix next time; changing the choice after seeing the scores would
have defeated the point of having a rule.

## Running every day, unattended

**At most one forecast a day.** The record is written with a create-only write, so a retry, a
second trigger or a crash halfway can't produce a second one. The record comes first and
publishing second: a failed save means nothing is published.

**A watchdog on a separate cloud.** The schedule lives in Prefect Cloud. A small AWS Lambda checks
at 08:00 that the morning's record exists; if it doesn't, it starts the run and sends an email,
and at 09:00 it checks again. On 2026-12-23 the schedule was paused on purpose to prove it: the
watchdog noticed, started the run, and the day ended with exactly one record.

**Monitoring that tells rather than breaks.**

- Each day is scored, and the running record against every baseline is public.
- Once a week, Evidently compares recent inputs with the training data. Its alarm levels were
  set from normal past weeks, because the tool's defaults flagged every normal week they were
  tried on.
- If the model does worse than persistence for long enough, a flag asks for a retrain. Flags
  send an email and open an issue; they never stop a forecast, and a person decides.

**Access kept narrow.** The daily job holds no AWS key: it trades a short-lived identity token
for a role that can write only where it needs to. Raw data, records and models stay in a private
bucket, and the public one holds derived JSON only, checked against a strict schema and scanned
for secrets before each upload. The AWS setup is in Terraform, apart from a few pieces made by
hand.

More in [how it runs](docs/how-it-runs.md).

## How it's tested

The working rule is to write the check before the code. The strictest checks cover what must
never happen.

- **Property tests** (Hypothesis) generate awkward cases instead of listing them: no input from
  the future changes a forecast, no other monitor changes this one's result, and every time
  conversion survives daylight saving.
- **Failure tests** break the daily job at each step in turn and check that the day never gets a
  second record.
- **Mutation tests** (mutmut) plant small bugs in the code and check that some test notices.
- **The page** is opened in a real browser at phone and desktop widths and checked for
  accessibility.
- **The words are tested too.** Every figure in the write-up and on this page is written by the
  pipeline from one results file, and CI fails if a number is typed by hand or out of date.

CI runs these on every pull request, apart from the mutation tests, with strict type checks,
linting, Terraform tests and a secret scan. Mutation tests run on demand, on the modules a change
touches.

## Limits

- **One city, one pollutant, one test year.** A single year can be unusual.
- **Live scores use provisional readings.** EPA's checked record arrives months later, and the
  live days haven't been re-scored against it.
- **The CAMS comparison on 2025 is harder on AirWatch than real life was:** the archive holds a
  fresher CAMS forecast than anyone had at 06:00. The live comparison uses CAMS as it stood each
  morning.
- **No range on each forecast.** It gives one number per monitor, not how sure it is.
- **One maintainer.** There is no second reviewer, staging copy or on-call rota.

[Limits and next steps](docs/limits.md) gives the sizes, and what a team would add.

## The tools

| Job | Tool | Why this one |
| --- | --- | --- |
| Daily schedule | Prefect Cloud | A real orchestrator with free managed runs |
| Backup trigger | AWS EventBridge and Lambda | Keeps working when the main scheduler doesn't |
| Storage | Amazon S3 | Create-only writes make "at most once" a property of the storage |
| Models | PyTorch, scikit-learn, XGBoost, LightGBM | One or more from each family, all on a PC's CPU |
| Experiment log | MLflow | Kept locally and backed up; the daily job never depends on it |
| Drift | Evidently | A weekly check, kept out of the daily job's install |
| Infrastructure | Terraform | Reviewable, testable and repeatable |
| The page | Plain HTML, CSS and JavaScript on GitHub Pages | No outside scripts, nothing to keep running |
| Packaging | uv | One lock file; the cloud jobs install exact, hashed versions from it |
| The write-up | Zensical | Numbers come from the results file when it's built |

It is built to fit in free tiers, with a small budget alarm on AWS.

## Run it yourself

You need [uv](https://docs.astral.sh/uv/) and Git. The core tests run offline, with no keys and no
cloud account:

```bash
git clone https://github.com/siddharthps/pm25-forecast.git
cd pm25-forecast
uv sync --frozen
PYTHONWARNDEFAULTENCODING=1 uv run pytest
```

That last line is for Bash; [DEVELOPMENT.md](DEVELOPMENT.md) has the PowerShell form and every
other command. Training, the history downloads and a dry run of the forecast read the project's
private bucket, so they need your own AWS setup ([infra/](infra/README.md)) and, for EPA's
history, a free API key.

## Find your way around

| Folder | What's in it |
| --- | --- |
| [`src/airwatch/`](src/airwatch) | The code, one package per job: observations, weather, validation, features, training, evaluation, forecast, monitoring, watchdog |
| [`tests/`](tests) | Unit, property and integration tests, the browser checks and the page's own tests |
| [`docs/`](docs) | The write-up: what was found, and how far to trust it |
| [`results/`](results) | The one file every figure comes from, and the charts' data |
| [`infra/`](infra) | The AWS setup in Terraform |
| [`site/`](site) | The live page |
| [`notes/`](notes) | The working records: the spec, the decisions log and the journal |

**Short on time?** Read [the bottom line](docs/index.md), then
[the leakage property test](tests/property/test_feature_leakage.py) and
[the write-once record](src/airwatch/forecast/record.py).

**Curious how choices were made?** [The decisions log](notes/DECISIONS.md) has each one with its
date, its reasons and what was turned down. [The journal](notes/JOURNAL.md) has the mistakes.

## Data and credits

The air quality data come from the agencies that operate the monitors: Maricopa County Air
Quality Department, Arizona Department of Environmental Quality and Pinal County Air Quality
Control District, through the U.S. EPA AirNow program
([AirNow partners](https://www.airnow.gov/partners/)). AirNow data are preliminary and not
validated. The checked history is from EPA's Air Quality System.

Weather and CAMS data come through [Open-Meteo](https://open-meteo.com/)
([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)), summarised here into daily values.
Generated using Copernicus Climate Change Service information 2009–2024. Contains modified
Copernicus Atmosphere Monitoring Service information 2022–2026. Neither the European Commission nor
ECMWF is responsible for any use that may be made of the Copernicus information or data it
contains.

The code is under the [MIT license](LICENSE). The data keep their own terms.

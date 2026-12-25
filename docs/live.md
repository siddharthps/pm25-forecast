# The live record: how the daily forecasts have scored

!!! note "Draft"
    A snapshot as of {{ results.live.as_of }}, taken once.
    [The live page](https://siddharthps.github.io/pm25-forecast/) has today's numbers.

## The answer

From {{ results.live.model.first_day }} to {{ results.live.as_of }},
{{ model_name(results.headline.model) }} issued each day's forecast. Over those
{{ results.live.model.days_scored }} days its MAE was {{ results.live.model.mae }} µg/m³.
Against each baseline, on the same monitor-days:

| Baseline | Its MAE (µg/m³) | Gap | Interval ({{ results.design.ci_level }}%) | Verdict |
| --- | --- | --- | --- | --- |
| {{ model_name("persistence", "short") }} | {{ results.live.model_vs.persistence.mae }} | {{ results.live.model_vs.persistence.gap }} | {{ results.live.model_vs.persistence.ci_low }} to {{ results.live.model_vs.persistence.ci_high }} | {{ results.live.model_vs.persistence.verdict }} |
| {{ model_name("climatology", "short") }} | {{ results.live.model_vs.climatology.mae }} | {{ results.live.model_vs.climatology.gap }} | {{ results.live.model_vs.climatology.ci_low }} to {{ results.live.model_vs.climatology.ci_high }} | {{ results.live.model_vs.climatology.verdict }} |
| {{ model_name("cams", "short") }} | {{ results.live.model_vs.cams.mae }} | {{ results.live.model_vs.cams.gap }} | {{ results.live.model_vs.cams.ci_low }} to {{ results.live.model_vs.cams.ci_high }} | {{ results.live.model_vs.cams.verdict }} |

The gap is the baseline's MAE minus the model's, so a positive one means the model was closer.
The verdict follows [the rule fixed before any result](forecast.md).

### The live forecast against what happened

{{ chart("chart_live.json") }}

The model broadly followed the rise and fall of the city's mean, but it leaned high: on most
of its days, the forecast mean was above the measured one.

## How we know

- **Recorded before the day.** Each forecast was saved the day before the one it is for, with a
  write that can't replace an earlier record ([how it runs](how-it-runs.md)).
- **Scored once.** Each day is scored once, on the second morning after it, from a fresh
  download of its AirNow hours, when the hourly files have settled; if that run fails, a later
  one scores it. A monitor without a valid day is left out of that day's score.
- **The record is split by forecaster.** The model is scored only on days it issued. From
  {{ results.live.launch_period.first_day }} until the model took over, the page published
  persistence: {{ results.live.launch_period.days_scored }} days, with an MAE of
  {{ results.live.launch_period.mae }} µg/m³. Those were different days, so that number is not
  a comparison with the model.
- **One set of rows.** The table uses only monitor-days where the model and all the baselines
  have a value. CAMS is its forecast as issued, saved each morning; climatology comes from a
  table frozen from the training years.
- **The end date came first.** The snapshot's date, its rows and its rule for missing days
  were written down on 2026-12-16, before the period ended. In the model's period no day was
  missed, and none fell back to persistence.

## How far to trust it

- **It is short.** The interval resamples blocks of {{ results.design.bootstrap_block_days }}
  days, and {{ results.live.model.days_scored }} days hold few of them. An interval built
  on so few blocks can be too narrow, so the [test year](models.md) is the stronger evidence.
- **It is one stretch of December.** It says nothing about summer, or about a smoke episode.
- **It isn't a before and after.** The live MAE and the test year's,
  {{ results.headline.test_mae }} µg/m³, come from different days, so their difference doesn't
  show the model getting better or worse.
- **The high lean is an observation.** It was seen in this snapshot, not tested, and nothing
  was adjusted for it.
- **The readings are preliminary.** Scores use AirNow, not EPA's checked record
  ([limits](limits.md)).

## Where to look next

- [How it runs](how-it-runs.md): the daily job, its backup and the drill.
- [Limits and next steps](limits.md): what would change the answer.

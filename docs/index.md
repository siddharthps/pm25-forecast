# Bottom line

!!! note "Draft"
    The 2025 test and the live snapshot are final.

## What AirWatch does

Every morning at 06:00 Chicago time, AirWatch forecasts tomorrow's average level of fine
particles (PM2.5) at {{ results.design.monitors }} air monitors in the Phoenix metro area, and
publishes it on [the live page](https://siddharthps.github.io/pm25-forecast/). Each forecast is
saved once, before it goes public, then scored once the day's readings are in.

## The answer

The forecaster is **{{ model_name(results.headline.model) }}**, picked by a rule fixed before any
result was seen. On 2025, a year set aside while it was built and read once at the end, its
forecasts were off by {{ results.headline.test_mae }} µg/m³ on average. Against the simple ways
of guessing tomorrow:

| Compared with | Its average error (µg/m³) | Its error minus AirWatch's | Likely range ({{ results.design.ci_level }}%) | Verdict |
| --- | --- | --- | --- | --- |
| {{ model_name("persistence") }} | {{ results.test_vs.persistence.mae }} | {{ results.test_vs.persistence.gap }} | {{ results.test_vs.persistence.ci_low }} to {{ results.test_vs.persistence.ci_high }} | {{ results.test_vs.persistence.verdict }} |
| {{ model_name("climatology") }} | {{ results.test_vs.climatology.mae }} | {{ results.test_vs.climatology.gap }} | {{ results.test_vs.climatology.ci_low }} to {{ results.test_vs.climatology.ci_high }} | {{ results.test_vs.climatology.verdict }} |
| {{ model_name("cams") }} | {{ results.test_vs.cams.mae }} | {{ results.test_vs.cams.gap }} | {{ results.test_vs.cams.ci_low }} to {{ results.test_vs.cams.ci_high }} | {{ results.test_vs.cams.verdict }} |

A positive difference means AirWatch's forecasts were closer. The verdict is "better" only if
the whole likely range is above zero, "worse" if it is all below zero, and "no clear
difference" otherwise. The rule was written down before any result.

## Live, as of {{ results.live.as_of }}

Since it took over on {{ results.live.model.first_day }}, the model has been scored on
{{ results.live.model.days_scored }} days, off by {{ results.live.model.mae }} µg/m³ on average.
Against {{ model_name("persistence", "short") }}:
**{{ results.live.model_vs.persistence.verdict }}**, on one stretch of December.
Before that, from {{ results.live.launch_period.first_day }}, the page published the simple
guess, scored apart. [The live page](https://siddharthps.github.io/pm25-forecast/) shows
today's numbers.

## How we know

- The model learned from 2009–2024. Each year from {{ results.cv.first_year }} on was scored
  by a version trained only on the days before it.
- The models to try, the scores and the rule for choosing were written down before any result.

## How far to trust it

- **Not an alarm:** it missed more than half of 2025's monitor-days rated "Unhealthy for
  Sensitive Groups" or worse ([models](models.md)).
- **Predicted weather:** it learned from measured weather but forecasts with predicted
  weather. Tried on a simpler model over the second half of 2024, that raised the average
  error by {{ results.skew.weather_forecast_vs_observed_mae_gap }} µg/m³. The scores
  above include it.
- **Provisional readings:** live scores use AirNow's provisional values, read once they stop
  changing; EPA's checked record replaces them later. Over 2019–2024, values of that kind
  differed from the checked record by {{ results.skew.airnow_vs_aqs_mae_gap }} µg/m³ on
  average.

## Where to look next

- [The forecast](forecast.md): what is predicted, and how it is scored.
- [The data](data.md) and [models and evaluation](models.md): how the result was reached.
- [The live record](live.md) and [how it runs](how-it-runs.md): the daily job and its scores.
- [Limits and next steps](limits.md): what would change the answer.

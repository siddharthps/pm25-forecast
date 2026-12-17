# The forecast: what is predicted, and how it is scored

!!! note "Draft"
    Every result here is a design choice, fixed before any result was seen.

## The answer

**What is predicted.** Each morning, for each air monitor in the Phoenix metro area, AirWatch
predicts tomorrow's mean PM2.5 in µg/m³ over the local calendar day (D-005). One model is
pooled across all monitors: it learns from every monitor's history at once, and a monitor's
identity is one of its inputs. The target is per monitor because a city-wide average changes
meaning whenever a monitor opens or closes.

**When.** The run starts at 06:00 Chicago time on day D and forecasts D+1 (D-019). It may use
only what existed before 06:00: complete observations up to the end of the day before, and the weather
forecast run most recently published before then. Day D itself isn't over, so none of it is
used. The issue time follows the publisher's clock; Phoenix's day before has ended hours earlier.

**A valid day.** A monitor's daily value is the mean of its hourly readings, with co-located
instruments averaged hour by hour first. A day with too many hours missing has no value, and
is neither a label nor a score (the threshold is in the project's
[key definitions](https://github.com/siddharthps/pm25-forecast/blob/main/notes/SPEC.md#key-definitions-pinned-here-used-everywhere)).

**How it is scored.** The headline metric is the mean absolute error (MAE): the average, over
every monitor-day, of how far the forecast was from what happened, in µg/m³ (D-009). PM2.5 is
right-skewed, so a squared error would be ruled by a few smoke days; MAE reads as "off by this
much on a typical day". The root mean squared error, a skill score against persistence (one
minus the model's MAE over persistence's) and recall on days rated "Unhealthy for Sensitive
Groups" or worse are reported beside it. None of them is used to choose a model.

**The bars to beat.** {{ results.design.baselines }} baselines, each scored on the same rows
as the model (D-009):

- **{{ model_name("persistence") }}:** the forecast for D+1 is the mean of the day before D,
  the last complete day at 06:00. It skips a day, since D isn't over at the issue time; that
  is the honest version of "tomorrow like today".
- **{{ model_name("climatology") }}:** each monitor's usual level for that day of the year,
  smoothed, from the training years only.
- **{{ model_name("cams") }}:** the Copernicus Atmosphere Monitoring Service's PM2.5 forecast
  at the monitor's position, through Open-Meteo. It is the outside, physics-based bar. Its
  history starts in 2022, so inside cross-validation it is compared only on the years it
  covers.

**The variants.** {{ results.design.variants }} models, one or more from each family, declared
before any result: ridge regression, a random forest, XGBoost, LightGBM, an LSTM and a TCN
(D-010). [Models and evaluation](models.md) describes each and how it was tuned.

## How we know

**The split is by time (D-008).**

- **Development, 2009–2024:** every choice of features, settings and model was made here, by
  rolling-origin cross-validation. There are {{ results.design.cv_folds }} folds, one per
  validation year from {{ results.cv.first_year }} to {{ results.cv.last_year }}. Each fold
  trains on every day before its year and validates on that whole year, with a one-day gap
  between them, so no training day touches a validation day. The window grows by a year
  each fold.
- **Test, 2025:** set aside, read once at the research freeze by one script, after the model
  was chosen. Nothing about it was printed or logged during development, and it can't change
  the choice.
- **Live:** every forecast since launch, recorded before its day, is a second test that no
  choice could have seen.

**The choice is a rule (D-010).** The headline model has the lowest mean CV MAE over the
folds. If a simpler model is within one paired standard error of it, the simpler one wins,
in the order ridge, random forest, the boosted-tree libraries, the neural networks.
The rule, the metric and the variants were all fixed before the first CV result.

**A win is a verdict, not a gap (D-045).** Each comparison with a baseline reports the gap
(the baseline's MAE minus the model's; positive means the model was closer) and a
{{ results.design.ci_level }}% interval from a circular block bootstrap. Each resample draws
blocks of {{ results.design.bootstrap_block_days }} consecutive days, keeping every monitor of
a drawn day together, since nearby days and monitors share the same air; there are
{{ results.design.bootstrap_resamples }} resamples with a fixed seed. The verdict is `better`
if the whole interval is above zero, `worse` if it is wholly below, and `no clear difference`
otherwise. The pipeline writes the verdict, and the pages quote it. The intervals are reported
only: they never touch the choice of model.

## How far to trust it

- **One test year.** A single year can be unusual: a mild smoke season would flatter every
  forecaster. The interval shows how much of a gap could be luck; it can't show what a
  different year would bring. The live record is the second check.
- **What counts as success.** The project aims at an honest record: a page that updates daily
  without manual help, a split by time, a baseline to beat and a test read once. Beating a
  baseline is what the record measures, not what it needs; whatever the verdicts are, the
  [bottom line](index.md) shows them against every baseline, on the test year and live.
- **CAMS's history is a stronger bar than CAMS was live.** How it was stitched, and what that
  does to the comparison, is on [the data](data.md) and [limits](limits.md) pages.

## Where to look next

- [The data](data.md): where the readings and the weather come from, and what the checks
  found.
- [Models and evaluation](models.md): the variants, their features and tuning, and the result.
- [The live record](live.md): how the daily forecasts have scored.

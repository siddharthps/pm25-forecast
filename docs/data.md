# The data: where it comes from, and what the checks found

!!! note "Draft"
    Every count here comes from the validation and skew reports that `results/results.json`
    names; none is a model's score.

## The answer

**The city.** Phoenix, chosen by a data check whose rules were fixed before any candidate's
data was fetched. Chicago, Salt Lake City, Los Angeles and Phoenix were scored on
coverage alone, never on a model result: enough monitors in both EPA sources, years
of hourly history, complete days and bad-air days.
Only Phoenix passed every rule, with {{ results.design.monitors }} qualifying monitors.

**PM2.5 for training: EPA's Air Quality System (AQS).** AQS holds the checked, final record,
back to 2009. Labels are built from its *hourly* data, not its daily summaries, with
the project's own rule for a valid day. Only continuous instruments of the federal
equivalent kind are used, the same kind that reports live, so a label and a live input
measure the same thing. Over the whole download, 2009 to the end of 2025, the
validation report read {{ results.validation.aqs.rows_in }} hourly AQS rows, kept
{{ results.validation.aqs.rows_kept }} and excluded
{{ results.validation.aqs.rows_excluded }}.

**PM2.5 live: AirNow.** AQS can't drive a live forecast: agencies file their data up to a
quarter later. AirNow carries the same monitors hour by hour, provisionally. Every
daily forecast runs the checks below, except those that need outside site records, and a hard
finding stops it before any record is written. On 2026-11-23, the report read
{{ results.validation.airnow.rows_in }} AirNow rows, kept
{{ results.validation.airnow.rows_kept }} and excluded {{ results.validation.airnow.rows_excluded
}}.

**Weather.** Training uses ECMWF's reanalysis, the weather as it was, rebuilt from
observations; forecasting uses NOAA's GFS forecasts. Both come through Open-Meteo at each
monitor's coordinates, with the same hourly variables: temperature, humidity, wind, rain,
pressure, cloud and sunshine.

**The weather a past forecast would have had.** For the test year and the forecasts-only
variant, each hour of D+1 takes the archive's oldest fixed offset: a GFS run already about a
day old at the issue time. Newer offsets land on runs published after 06:00 or minutes
before it, and would leak. The live job uses the newest run out before it starts, which is
fresher, so the test errs against the model.

**CAMS, the physics baseline.** Open-Meteo's CAMS history is stitched: each
hour comes from the first half-day of some run, so on paper CAMS forecasts less than half a
day ahead. A real CAMS forecast for D+1 at 06:00 looks more than a day ahead. No as-issued
CAMS forecast from 2025 survives, so the test's CAMS bar is the stitched history, stronger
than CAMS was live. From {{ results.cams_check.first_day }} to
{{ results.cams_check.last_day }}, over {{ results.cams_check.monitor_days }} monitor-days
scored against AirNow, the as-issued forecast's MAE minus the stitched history's was
{{ results.cams_check.mae_gap }} µg/m³. Each morning,
the daily job saves CAMS's forecast as issued, beside the forecast record, so the live
comparison is fair.

## How we know

**Known at the issue time means published strictly before it.** A row stamped exactly
at 06:00 isn't known at 06:00. AirNow rewrites each hourly file for hours after its hour, so
the daily run drops and counts every row published later. The features and the CAMS
save do the same, and property tests check it.

**Raw data is kept as received.** Judging happens
downstream, where every rule is visible: a guessed upper bound once blocked a real New
Year's fireworks reading.

**A validation report on every source,** by class of problem:

| Class | What it catches |
| --- | --- |
| Duplicates | the same site, instrument and hour twice |
| Implausible values | outside its instrument's range in AQS's method table; a long run of identical hours |
| Coverage gaps | a site-month short of usable hours; a listed site with no rows; a quarter missing |
| Wrong entity | a row from a site that isn't listed, or a listed site outside the metro area |
| Key reuse | a site whose sources place it far apart, or whose instrument changed |
| Dates | an hour that hasn't ended yet, or outside its monitor's active dates |
| Units | AirNow rows in a unit other than µg/m³ |

A fault in a source stops the run; a problem in some rows is reported, and the rule says
whether they are kept. Downloaded weather and CAMS files have their own report: missing or
misdated hours, and values outside a physical range.

**The daily record's edge cases.** A monitor without a valid day before D is left out
of that day's forecast and listed in the record with its hour count, never filled from an
older day. With no monitor left, the run writes no record, so a retry can succeed once
AirNow's files arrive.

**The test year's inputs.** The 2025 feature table is built only inside the single
test read, on the archived GFS forecasts as issued, with a lead-in before
January, so the first windows hold forecast days, as live ones do.

## How far to trust it

- **AirNow against AQS.** Over 2019–2024, at the training monitors, AirNow's values
  differed from AQS's labels by {{ results.skew.airnow_vs_aqs_mae_gap }} µg/m³ on average.
  The archive holds AirNow as it stood a day or more after each hour, not its first version.
  Live scores read a day once its files stop changing, so the figure fits them; the
  forecast's own inputs, read earlier, may differ more.
- **Site-days without a label in 2025.** From 2025-12-22, Durango Complex's hours
  were filed under a temporary second site ID, and South Phoenix has no label from 2025-11-20,
  an outage. Other unlabelled days had too few hours. The test scores a site-day only
  where the site's own ID has a label, as
  cross-validation does: those days are counted, not scored or borrowed.
- **History depth.** Most of these monitors' hourly records begin between 2010 and 2012, Casa
  Grande's in 2015 and Hidden Valley's in 2016, so the early development years hold fewer
  monitors than the last.

## Where to look next

- [Models and evaluation](models.md): the features built from these sources.
- [Limits and next steps](limits.md): what the CAMS and weather gaps do to the comparison.

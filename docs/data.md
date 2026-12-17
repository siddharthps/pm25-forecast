# The data: where it comes from, and what the checks found

!!! note "Draft"
    Every count here comes from the validation and skew reports that `results/results.json`
    names; none is a model's score.

## The answer

**The city.** Phoenix, chosen by a data check whose rules were fixed before any candidate's
data was fetched (D-006). Chicago, Salt Lake City, Los Angeles and Phoenix were scored on
coverage alone, never on a model result: enough monitors in both EPA sources, enough years
of hourly history, enough complete days and enough bad-air days.
Only Phoenix passed every rule (D-030).

**PM2.5 for training: EPA's Air Quality System (AQS).** AQS holds the checked, final record,
back to 2009 (D-004). Labels are built from its *hourly* data, not its daily summaries, with
the project's own rule for a valid day (D-032). Only continuous instruments of the federal
equivalent kind are used, the same kind that reports live, so a label and a live input
measure the same thing. Over the whole download, 2009 to the end of 2025, the
validation report read {{ results.validation.aqs.rows_in }} hourly AQS rows, kept
{{ results.validation.aqs.rows_kept }} and excluded
{{ results.validation.aqs.rows_excluded }}. These are counts of readings, not of any forecast.

**PM2.5 live: AirNow.** AQS can't drive a live forecast: agencies file their data up to a
quarter later. AirNow carries the same monitors hour by hour, provisionally (D-004). The
same checks run inside every daily forecast, and a hard finding stops it before any record
is written. On one day's run, 2026-11-23, the report read
{{ results.validation.airnow.rows_in }} AirNow rows, kept
{{ results.validation.airnow.rows_kept }} and excluded {{ results.validation.airnow.rows_excluded }}.

**Weather (D-051).** Training uses ECMWF's reanalysis, the weather as it was, rebuilt from
observations; forecasting uses NOAA's GFS forecasts. Both come through Open-Meteo at each
monitor's coordinates, with the same hourly variables: temperature, humidity, wind, rain,
pressure, cloud and sunshine.

**The weather a past forecast would have had.** For the test year and the forecasts-only
variant, each hour of D+1 takes the archive's oldest fixed offset: a GFS run already about a
day old at the issue time. Newer offsets land on runs published after 06:00 or minutes
before it, and would leak. The live job uses the newest run out before it starts, which is
fresher, so the test errs against the model.

**CAMS, the physics baseline (D-052, D-053).** Open-Meteo's CAMS history is stitched: each
hour comes from the first half-day of some run, so on paper CAMS forecasts less than half a
day ahead. A real CAMS forecast for D+1 at 06:00 looks more than a day ahead. No as-issued
CAMS forecast from 2025 survives, so the test's CAMS bar is the stitched history, stronger
than CAMS was live. Each morning now, the daily job saves CAMS's forecast as issued,
beside the forecast record, so the live comparison is fair.

## How we know

**Known at the issue time means published strictly before it (D-064).** A row stamped exactly
at 06:00 isn't known at 06:00. AirNow rewrites each hourly file for hours after its hour, so
the daily run drops and counts every row published later (D-034). The features and the CAMS
save follow the same rule, and property tests check it.

**Raw data is kept as received (D-031).** Downloads keep every reading. Judging happens
downstream, where every rule is visible: a guessed upper bound once blocked a real New
Year's fireworks reading.

**A validation report on every source (D-033, D-054).** It checks whole classes of problem,
not single cases:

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
whether they are kept.

**The daily record's edge cases (D-034).** A monitor without a valid day before D is left out
of that day's forecast and listed in the record with its hour count, never filled from an
older day. With no monitor left, the run writes no record, so a retry can succeed once
AirNow's files arrive.

**The test year's inputs (D-112).** The 2025 feature table is built only inside the single
test read, from the same sources: the archived GFS forecasts as issued, with a lead-in before
January, so the first windows hold forecast days, as live ones do.

## How far to trust it

- **AirNow against AQS (D-077).** Over 2019–2024, at the training monitors, AirNow's values
  differed from AQS's labels by {{ results.skew.airnow_vs_aqs_mae_gap }} µg/m³ on average.
  The archive holds AirNow as it stood a day or more after each hour, not its first version.
  Live scores read a day once its files stop changing, so the figure fits them; the
  forecast's own inputs, read earlier, may differ more.
- **Site-days without a label in 2025 (D-106).** From 2025-12-22, Durango Complex's hours
  were filed under a temporary second site ID, and South Phoenix's record stops in late 2025,
  an outage. The test scores a site-day only where the site's own ID has a label, as
  cross-validation does: those days are counted, not scored or borrowed.
- **History depth.** Phoenix's hourly instruments began reporting between 2010 and 2012, so
  the first development years hold fewer monitors than the last.

## Where to look next

- [Models and evaluation](models.md): the features built from these sources.
- [Limits and next steps](limits.md): what the CAMS and weather gaps do to the comparison.

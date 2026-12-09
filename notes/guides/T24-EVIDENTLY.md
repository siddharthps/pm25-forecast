# T24: The first Evidently report and the flag drill (owner, about 40 min over two days)

Written 2026-12-09 for #236 (D-023: you run each new tool the first time). The design is in
[D-086](../DECISIONS.md), [D-088](../DECISIONS.md) and [D-089](../DECISIONS.md). Do these
**after #236's PR is merged**, from an up-to-date `main`.

Commands are bash. In Claude Code, type each one after `!` so its output lands in the chat. Run
every command from the repo folder (`cd ~/code/pm25-forecast`). Log in to AWS first (it lasts 8
hours):

```bash
aws sso login --profile pm25
```

There are three parts. Part A can be done any day; part B needs Monday 2026-12-14's 07:00
run; part C sends a real email and opens a real GitHub issue at the watchdog's next check
(08:00 or 09:00 Chicago time).

---

## A. Your first report, saved on this PC (10 min)

The weekly check compares the model's inputs over the last 28 days with the same season of
the 2009 to 2024 years it learned from, one column at a time, and calls a column drifted when
its distance reaches its threshold (D-086). Evidently builds that comparison as one HTML page.
Here you build this week's page yourself, on the real data, as a dry run: it writes nothing to
AWS.

1. **Build and save it** (about 1 min, mostly loading Evidently):

   ```bash
   AWS_PROFILE=pm25 uv run python -m airwatch.monitoring.drift_job \
     --html data/reports/drift/first-report.html
   ```

   Expect two log lines: the verdict (`drift 2026-12-09: scored, 28 of 28 days, … no flag`
   or similar) and `report saved locally (… bytes)`, about 5 MB. The file is under `data/`,
   which git ignores. A second run with the same name refuses to overwrite it: pick another
   name.
2. **Open it** in your browser (double-click the file, or
   `start data/reports/drift/first-report.html`). It needs no internet: Evidently bundles
   its own scripts.
3. **What to look at:**
   - the summary at the top: how many columns were checked and how many drifted;
   - one column's panel, for example `temp_mean`: the two distributions (reference and
     current) and the distance (normed Wasserstein for a number, Jensen-Shannon for the
     `monitor` column);
   - that no column is a calendar feature: they drift by construction, so D-013 leaves
     them out.
4. **Tell me** the verdict line and anything in the page that surprised you. Don't paste
   values from it: they stay on this PC.

---

## B. Monday's first scheduled report (5 min, after 08:00 on 2026-12-14)

Monday's 07:00 run writes the week's report to the private bucket, then its summary, then the
public verdict (D-088). Fetch the report and compare it with yours:

```bash
aws s3 ls s3://pm25-forecast-data-65bc08/reports/drift/week=2026-12-14/ --profile pm25
aws s3 cp s3://pm25-forecast-data-65bc08/reports/drift/week=2026-12-14/report.html data/reports/drift/week-2026-12-14.html --profile pm25
```

The first command should list `report.html` and `summary.json` (and `flag.json` only if a
column drifted). Open the copy as in A.2. It should look like yours, with a window ending on
the 14th. Tell me what the listing shows; I'll check the public `drift/latest.json`, its
minutes and the watchdog's 09:00 check (journal Next 5).

---

## C. The drill: a test flag sent end to end (15 min over two days)

This is success criterion 8: a flag that travels the real path. You write a **drill** drift
flag into the private bucket; the watchdog's next check relays it as it would a real one: an
email with DRILL in the subject and a GitHub issue titled `[DRILL] Drift flag: …`. A drill flag
lives under `reports/flags/drill/` and keeps its own markers, so it can't use up a real flag's
(D-089). Its one column is named `drill`, which no input is.

1. **Dry run** (1 min): it shows the file it would write, and writes nothing.

   ```bash
   AWS_PROFILE=pm25 uv run python -m airwatch.monitoring.drill
   ```

   Expect `would write reports/flags/drill/drift/week=<today>/flag.json` and the body:
   `"kind": "drift"`, `"columns": ["drill"]`, `"count": 1`, `"rule": "D-086"`.
2. **Write it** (1 min):

   ```bash
   AWS_PROFILE=pm25 uv run python -m airwatch.monitoring.drill --apply
   ```

   Expect `wrote reports/flags/drill/…; the watchdog's next check relays it`. Running it again
   writes nothing (`already exists`): one drill per day. Note the time.
3. **Wait for the next check** (08:00 Chicago time; 09:00 if 08:00 is somehow missed). Nothing to
   run: this is the real path.
4. **Check the email** (5 min). Subject starting `[pm25-forecast] DRILL`, saying 1 input
   drifted for the week ending the drill's day, naming `drill`. Like a real flag's, its text
   points to the private bucket's report folder for that week: for a drill there is no report
   there, and that's expected.
5. **Check the issue** (5 min). In this repo's **Issues**, one new issue
   `[DRILL] Drift flag: 1 inputs drifted (week of <day>)`, opened by your token's account,
   with the flag's key in its body. Exactly one, even though two checks ran that morning. Then
   **close it** with a comment "Drill checked".
6. **Tell me** the email's arrival time and subject, and the issue's number. I'll read the
   relay's log line and the markers under `reports/flag-relay/drill/` (an email and an issue
   attempt, each with its done marker), and put the evidence in the journal.

**If the email or the issue doesn't come by 09:30:** tell me before running anything. Don't
write a second drill or invoke the Lambda by hand: the markers say what happened, and a
retry is the relay's job (D-089). The watchdog sends an error email if a step failed.

---

**If something fails:** copy me the error's first lines, never a token or a value from the
report. To remove a drill flag before it's relayed, ask me first: once relayed, its markers
are the record.

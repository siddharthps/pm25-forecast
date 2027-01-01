# Style sheet: the write-up (D-022, D-044)

One page, covering `docs/` and the README. The checks named here enforce it in CI; a rule
that can't be checked is marked *(review)*.

## Docs or notes?

| Goes in `docs/` (published) | Goes in `notes/` (working records) |
| --- | --- |
| What was found, with its numbers, for a reader who wasn't there | How and when it was found: the journal |
| The method, at the level needed to trust the result, in words | Every decision and its why: DECISIONS.md, by its `D-0xx` |
| Limits and failures that change how far to trust a number | Traps, fixes, dead ends, tool trouble |

A docs page names no decision ID: a reader can't look one up. It says in words what was
decided, at the level needed to trust the result; the why and the alternatives stay in
DECISIONS.md (D-118). One home per fact; other pages link to it.

## Readers

The bottom line and the README's opening and results are for anyone: plain words, no unexplained
terms. The rest of the README is for a technical reader (D-122). The chapters
are for a technical reader, with each term defined at first use *(review)*.

## Numbers

- **Never type a number into prose.** Each comes from `results/results.json` through a macro,
  such as `{{ results.design.variants }}`. A result that is still null shows *(pending)*.
- **The README has no macros:** its tables are written from `results/` between markers by
  `airwatch.devtools.readme`; a core test fails on a stale one or a typed number (D-122).
- **Counts as words are numbers too:** "two" to "twelve" are banned in `docs/`
  (`styles/AirWatchDocs/NumberWords.yml`). "One" is allowed.
- **Allowed as typed text:** dates, years, clock times, decision and task IDs, issue numbers,
  `PM2.5`, `D+1`, versions with a `v`, list markers and link targets. The full list lives in
  `src/airwatch/devtools/docs_check.py`, which fails the build on anything else.
- **Charts are numbers:** each is drawn at build time from a data file in `results/`, never saved
  by hand. A page shows one with `{{ chart("chart_months.json") }}`; its title says what it
  answers, and its alt text and caption come from the data (`airwatch.evaluation.chart_text`,
  D-094).
- **Two decimals:** µg/m³ values (MAE, gaps, interval ends) and skill scores are shown to two
  decimals, rounded by the writer (`airwatch.evaluation.results`, D-080); a chart's data keeps
  full precision. Two values equal at two decimals are written as equal, never told apart in
  prose by a third digit.
- **Wins are verdicts, not adjectives:** a comparison with a baseline quotes the pipeline's
  verdict (`better`, `no clear difference` or `worse`, by D-045's rule). The prose never claims
  more than the verdict *(review, until the verdict text is checked)*.
- **Live numbers are dated:** quoted as of the snapshot date (`results.live.as_of`), with a link
  to the live page.

## Words

- **Banned words:** the list lives in `styles/AirWatch/Banned.yml` (Vale, an error in CI). They
  are hype or hedges that say nothing checkable. Replace each one with what happened and its
  number.
- **v1 lives on one page:** `docs/v1.md`, with no link, repo name or URL to the old code. The
  README and every other page name no earlier version (`v1`, `v2`); a test allows them only
  on that page (D-002, D-116).
- **Absolute words** ("never", "every", "only", "always"): test each against the failure path (a
  retry, a late run, a missing day) before keeping it *(review)*.
- When tightening, keep a sentence that qualifies a nearby claim. Cutting it can turn a hedged
  claim into a false guarantee *(review)*.
- **Model names:** a forecaster is never shown by its code key (`tcn`, `forest`). Each has two
  names in `airwatch.evaluation.names`, their one home: the **prose** name in sentences ("a
  temporal convolutional network (TCN)"), the **short** one in chart labels, table cells and
  later mentions after the prose name ("TCN"). A macro prints one with
  `{{ model_name(results.headline.model) }}` or `model_name(…, "short")`; the docs check fails a
  bare `results.….model` or `….forecaster` (#208). Typed by hand, write the same names.
  The live page's one-line description of whoever issued the day lives there too, and reaches
  the page through `latest.json`, never typed into `site/` (#224).

## Page template

```markdown
# Title: what the page answers

!!! note "Skeleton"      ← only until the prose is written after the freeze

## The answer            ← the result first, with its macros
## How we know           ← the method, citing D-entries
## How far to trust it   ← limits, gaps, what would change the answer
## Where to look next    ← links to the pages that build on this one
```

## Length

- The bottom line (`docs/index.md`) has a 400-word cap, and any other page 1,000 words.
  `docs_check.py` holds the caps and fails the build above them.
- Line length 100 (markdownlint).

## When prose gets written

- Skeletons (headings, bullets, charts) may come early. A section's prose comes once its results
  are frozen: design, CV, validation and skew sections are drafted before the freeze; the test
  result, the drill and the live record wait for theirs (D-117).
- **Verdict-neutral until the read:** a pending result appears only as its macro. No adjective
  and no sentence may assume its direction ("beats", "a clear gain"), so the draft is true
  whatever the read returns *(review)*.
- **Each page covers every decision in its "Built on" column** in OUTLINE.md, in words. The
  test (`tests/unit/test_docs_outline.py`) holds a phrase per page and decision, and fails a
  page that loses one or names an ID; explaining well is *(review)* (D-118).
- Check every claim against the actual output before it goes into a title, caption or page.
  Look up every cited study; never quote research from memory *(review)*.

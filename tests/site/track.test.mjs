import assert from "node:assert/strict";
import { test } from "node:test";

import {
  axisTicks,
  copernicusNotice,
  dateTicks,
  FORECAST_KEY,
  forecastRows,
  LAUNCH_KEY,
  launchRuns,
  loadTrack,
  rollingKey,
  rollingLines,
  rollingNote,
  rollingRows,
  shortDate,
  shownTrack,
  TRACK_LINES,
  TRACK_SHOWN_DAYS,
  TRACK_VERSION,
  trackSummaries,
} from "../../site/app.js";

const FORECASTERS = ["issued", "persistence", "cams", "climatology"];

function iso(start, offset) {
  const [y, m, d] = start.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d + offset)).toISOString().slice(0, 10);
}

function day(date, method, common = 10) {
  return {
    day: date,
    method,
    monitors: 10,
    forecast_mean: 10.04,
    actual_mean: 12.36,
    mae: 3.16,
    common,
    mae_common: Object.fromEntries(FORECASTERS.map((f) => [f, common ? 3.0 : null])),
  };
}

function point(date, method, mae = { issued: 3, persistence: 3, cams: 4, climatology: 5 }) {
  return { day: date, method, monitor_days: 70, mae };
}

/** The live shape on 2026-12-12: 14 launch days, 6 of them before CAMS, then one model day. */
function liveLike() {
  const days = [];
  for (let i = 0; i < 20; i += 1)
    days.push(day(iso("2026-11-20", i), "persistence", i < 6 ? 0 : 10));
  days.push(day("2026-12-10", "tcn"));
  const rolling = [];
  for (let i = 0; i < 8; i += 1) rolling.push(point(iso("2026-12-02", i), "persistence"));
  return {
    version: 1,
    preliminary: true,
    actual_source: "airnow",
    window_days: 7,
    forecasters: FORECASTERS,
    days,
    rolling,
  };
}

test("the charts show the latest 60 calendar days, ending at the last scored day", () => {
  assert.equal(TRACK_SHOWN_DAYS, 60);
  const track = liveLike();
  const shown = shownTrack(track);
  assert.equal(shown.first, "2026-10-12");
  assert.equal(shown.last, "2026-12-10");
  assert.equal(shown.span, 60);
  assert.equal(shown.days.length, 21);
  assert.equal(shown.rolling.length, 8);

  const long = { ...track, days: [], rolling: [] };
  for (let i = 0; i < 75; i += 1) long.days.push(day(iso("2026-11-01", i), "tcn"));
  for (let i = 6; i < 75; i += 1) long.rolling.push(point(iso("2026-11-01", i), "tcn"));
  const cut = shownTrack(long);
  assert.equal(cut.span, 60);
  assert.equal(cut.first, iso("2026-11-01", 15));
  assert.equal(cut.days.length, 60);
  assert.equal(cut.days[0].day, cut.first);
  assert.equal(cut.rolling[0].day, cut.first);
  assert.equal(cut.rolling.length, 60);
});

test("a gap in the scored days stays a gap: the window counts calendar days", () => {
  const track = liveLike();
  track.days = track.days.filter((d) => d.day !== "2026-12-01");
  const shown = shownTrack(track);
  assert.equal(shown.span, 60);
  assert.equal(shown.days.length, 20);
});

test("a track with no scored day shows nothing", () => {
  assert.equal(shownTrack({ ...liveLike(), days: [], rolling: [] }), null);
});

test("each run of persistence-issued days is one band, split at an unscored day", () => {
  const shown = shownTrack(liveLike());
  assert.deepEqual(launchRuns(shown.days), [{ first: "2026-11-20", last: "2026-12-09" }]);
  const days = [
    day("2026-12-01", "persistence"),
    day("2026-12-02", "persistence"),
    day("2026-12-04", "persistence"),
    day("2026-12-05", "tcn"),
    day("2026-12-06", "persistence"),
  ];
  assert.deepEqual(launchRuns(days), [
    { first: "2026-12-01", last: "2026-12-02" },
    { first: "2026-12-04", last: "2026-12-04" },
    { first: "2026-12-06", last: "2026-12-06" },
  ]);
  assert.deepEqual(launchRuns([day("2026-12-05", "tcn")]), []);
});

test("the issued line is drawn on model days only; the baselines on every point (D-103)", () => {
  const rolling = [
    point("2026-12-08", "persistence"),
    point("2026-12-09", "persistence"),
    point("2026-12-16", "tcn"),
    point("2026-12-17", "tcn"),
  ];
  const lines = rollingLines(rolling);
  assert.deepEqual(Object.keys(lines), FORECASTERS);
  assert.deepEqual(
    lines.issued.map((s) => s.map((p) => p.day)),
    [["2026-12-16", "2026-12-17"]],
  );
  for (const f of ["persistence", "cams", "climatology"]) {
    assert.deepEqual(
      lines[f].map((s) => s.map((p) => p.day)),
      [
        ["2026-12-08", "2026-12-09"],
        ["2026-12-16", "2026-12-17"],
      ],
      f,
    );
  }
  assert.deepEqual(lines.cams[0][0], { day: "2026-12-08", mae: 4, monitorDays: 70 });
});

test("a line breaks at a missing day and at a change of forecaster, never joins across", () => {
  const rolling = [
    point("2026-12-01", "tcn"),
    point("2026-12-02", "tcn"),
    point("2026-12-04", "tcn"),
    point("2026-12-05", "lstm"),
  ];
  const lines = rollingLines(rolling);
  assert.deepEqual(
    lines.issued.map((s) => s.map((p) => p.day)),
    [["2026-12-01", "2026-12-02"], ["2026-12-04"], ["2026-12-05"]],
  );
});

test("a forecaster without a value on a point is left out there, splitting its line", () => {
  const rolling = [
    point("2026-12-01", "tcn"),
    point("2026-12-02", "tcn", { issued: 3, persistence: 3, cams: null, climatology: 5 }),
    point("2026-12-03", "tcn"),
  ];
  const lines = rollingLines(rolling);
  assert.deepEqual(
    lines.cams.map((s) => s.map((p) => p.day)),
    [["2026-12-01"], ["2026-12-03"]],
  );
  assert.equal(lines.issued.length, 1);
});

test("after a change of forecaster, a note says why the lines stop and when they restart", () => {
  const shown = shownTrack(liveLike());
  assert.equal(
    rollingNote(shown),
    "Each line restarts when the issued forecaster changes, as it did on 10 Dec; " +
      "the next 7-day point needs 7 scored days from then (16 Dec at the earliest).",
  );
  const track = liveLike();
  track.days.push(...[1, 2, 3, 4, 5, 6].map((i) => day(iso("2026-12-10", i), "tcn")));
  track.rolling.push(point("2026-12-16", "tcn"));
  assert.equal(rollingNote(shownTrack(track)), "");
});

test("before any 7-day point, the note says when the first can come", () => {
  const track = liveLike();
  track.days = track.days.slice(6, 9);
  track.rolling = [];
  assert.equal(
    rollingNote(shownTrack(track)),
    "The first 7-day point needs 7 scored days (2 Dec at the earliest).",
  );
});

test("the Copernicus notice names the years of the days CAMS was compared on", () => {
  assert.equal(
    copernicusNotice(liveLike()),
    "Contains modified Copernicus Atmosphere Monitoring Service information 2026",
  );
  const track = liveLike();
  track.days.push(day("2027-01-02", "tcn"));
  assert.equal(
    copernicusNotice(track),
    "Contains modified Copernicus Atmosphere Monitoring Service information 2026–2027",
  );
  track.days = track.days.map((d) => ({ ...d, common: 0 }));
  assert.equal(copernicusNotice(track), "");
});

test("the folded tables hold every shown day and point, newest first, one decimal", () => {
  const shown = shownTrack(liveLike());
  const rows = forecastRows(shown);
  assert.equal(rows.length, 21);
  assert.deepEqual(rows[0], {
    date: "10 Dec 2026",
    forecast: "10.0",
    actual: "12.4",
    mae: "3.2",
    monitors: "10",
    issuedBy: "Model",
  });
  assert.equal(rows[20].issuedBy, "Persistence");
  const points = rollingRows(shown);
  assert.equal(points.length, 8);
  assert.deepEqual(points[0], {
    date: "9 Dec 2026",
    issued: "—",
    persistence: "3.0",
    cams: "4.0",
    climatology: "5.0",
    monitorDays: "70",
  });
});

test("each chart's spoken summary gives its span, its days and the persistence-issued days", () => {
  const s = trackSummaries(shownTrack(liveLike()));
  assert.equal(
    s.forecast,
    "Chart of the forecast against measured PM2.5, as city means, and each day's mean error: " +
      "21 scored days from 20 Nov to 10 Dec 2026. Persistence was issued from 20 Nov to 9 Dec. " +
      "The numbers are in the table below.",
  );
  assert.equal(
    s.rolling,
    "Chart of the 7-day mean error of the issued forecast and three baselines: " +
      "8 points from 2 Dec to 9 Dec 2026. Persistence was issued from 20 Nov to 9 Dec. " +
      "The numbers are in the table below.",
  );
  const none = shownTrack({ ...liveLike(), rolling: [] });
  assert.match(trackSummaries(none).rolling, /no 7-day point yet/);
});

test("dates read as day and short month, never shifted by a time zone", () => {
  assert.equal(shortDate("2026-12-01"), "1 Dec");
  assert.equal(shortDate("2026-12-01", true), "1 Dec 2026");
});

test("an axis tops out at a round step above the data", () => {
  assert.deepEqual(axisTicks(12.36), [0, 5, 10, 15]);
  assert.deepEqual(axisTicks(3.15), [0, 1, 2, 3, 4]);
  assert.deepEqual(axisTicks(48), [0, 10, 20, 30, 40, 50]);
  assert.deepEqual(axisTicks(0), [0, 1]);
  for (const v of [0.3, 1, 7.7, 19.9, 101, 612]) {
    const ticks = axisTicks(v);
    assert.ok(ticks.at(-1) >= v, `${v}: top ${ticks.at(-1)}`);
    assert.ok(ticks.length >= 2 && ticks.length <= 7, `${v}: ${ticks.length} ticks`);
  }
});

test("date labels never crowd: each step leaves room for a label, on any span and width", () => {
  for (const width of [240, 280, 600, 640]) {
    for (const span of [1, 7, 21, 60]) {
      const ticks = dateTicks(span, width);
      assert.ok(ticks.length >= 1, `${width}/${span}`);
      assert.equal(ticks[0], 0);
      for (let i = 1; i < ticks.length; i += 1) {
        const gap = ((ticks[i] - ticks[i - 1]) / span) * width;
        assert.ok(gap >= 48, `${width}/${span}: ${gap}px`);
      }
      assert.ok(ticks.at(-1) < span);
    }
  }
});

test("track.json is read only at its known version; a failure shows the page without it", async () => {
  assert.equal(TRACK_VERSION, 1);
  assert.deepEqual(await loadTrack(async () => liveLike()), liveLike());
  assert.equal(await loadTrack(async () => ({ ...liveLike(), version: 2 })), null);
  assert.equal(await loadTrack(async () => ({ ...liveLike(), days: "x" })), null);
  assert.equal(
    await loadTrack(async () => {
      throw new Error("403");
    }),
    null,
  );
});

test("each key names its marks once, the lines by their one name, the band last", () => {
  assert.deepEqual(
    rollingKey().map((k) => k.mark),
    [...TRACK_LINES.map((l) => `key-line ${l.key}`), "key-band"],
  );
  assert.deepEqual(
    rollingKey().map((k) => k.text),
    ["Issued forecast (model days only)", "Persistence", "CAMS", "Climatology", LAUNCH_KEY],
  );
  assert.equal(FORECAST_KEY.at(-1).text, LAUNCH_KEY);
  assert.equal(new Set(FORECAST_KEY.map((k) => k.mark)).size, FORECAST_KEY.length);
});

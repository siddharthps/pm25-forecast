import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  colorFor,
  DATA_BASE,
  DRIFT_KEY,
  DRIFT_UNAVAILABLE,
  dataBase,
  driftRows,
  driftVerdict,
  forecasterText,
  forecastHeading,
  formatDate,
  formatIssued,
  HISTORY_DAYS,
  historyRows,
  LOAD_ERROR,
  loadDrift,
  monitorView,
  scalePosition,
  sortByConcentration,
  windowDays,
} from "../../site/app.js";

const SCALE = [
  { name: "Good", low: 0, high: 50, color: "#00e400", text_color: "#000000" },
  { name: "Moderate", low: 51, high: 100, color: "#ffff00", text_color: "#000000" },
  {
    name: "Unhealthy for Sensitive Groups",
    low: 101,
    high: 150,
    color: "#ff7e00",
    text_color: "#000000",
  },
  { name: "Unhealthy", low: 151, high: 200, color: "#ff0000", text_color: "#000000" },
  { name: "Very Unhealthy", low: 201, high: 300, color: "#8f3f97", text_color: "#ffffff" },
  { name: "Hazardous", low: 301, high: 500, color: "#7e0023", text_color: "#ffffff" },
];

test("data comes from the public bucket by default", () => {
  assert.equal(dataBase(""), DATA_BASE);
  assert.equal(DATA_BASE, "https://pm25-forecast-public-65bc08.s3.amazonaws.com/");
});

test("a local preview may read a same-site folder", () => {
  assert.equal(dataBase("?data=./preview"), "./preview/");
  assert.equal(dataBase("?data=/preview/"), "/preview/");
});

test("a preview can never point the page at another site", () => {
  for (const bad of [
    "?data=https://evil.example/",
    "?data=//evil.example/",
    "?data=../outside/",
    "?data=javascript:alert(1)",
  ]) {
    assert.equal(dataBase(bad), DATA_BASE, bad);
  }
});

test("dates are calendar dates, never shifted by a time zone", () => {
  assert.equal(formatDate("2026-11-21"), "Saturday, 21 November 2026");
  assert.equal(formatDate("2026-03-08"), "Sunday, 8 March 2026", "a US DST change day");
});

test("the issue time is shown on Chicago's clock", () => {
  assert.equal(formatIssued("2026-11-20T12:00:00+00:00"), "20 Nov 2026, 06:00 Chicago time");
  assert.equal(formatIssued("2026-07-01T11:00:00+00:00"), "1 Jul 2026, 06:00 Chicago time");
});

test("a monitor's values are shown as given, with one decimal", () => {
  const view = monitorView({
    site_id: "040130019",
    site_name: "West Phoenix",
    pm25_ug_m3: 8,
    aqi: 44,
    category: "Good",
    color: "#00e400",
    text_color: "#000000",
  });
  assert.deepEqual(view, {
    name: "West Phoenix",
    pm25: "8.0 µg/m³",
    aqi: "44",
    category: "Good",
    color: "#00e400",
    textColor: "#000000",
  });
});

test("history shows the newest days first, up to the limit", () => {
  const days = Array.from({ length: 20 }, (_, i) => ({
    forecast_date: `2026-11-${String(30 - i).padStart(2, "0")}`,
    city: { aqi: i, category: "Good" },
  }));
  const rows = historyRows({ days });
  assert.equal(HISTORY_DAYS, 14);
  assert.equal(rows.length, 14);
  assert.equal(rows[0].date, "Monday, 30 November 2026");
  assert.equal(rows[0].aqi, "0");
});

test("the heading names the forecast day, never 'tomorrow'", () => {
  assert.equal(forecastHeading("2026-11-21"), "Forecast for Saturday, 21 November 2026");
});

test("each category takes an equal share of the band", () => {
  assert.equal(scalePosition(0, SCALE), 0);
  assert.equal(scalePosition(50, SCALE), 100 / 6, "top of Good: the end of segment 1");
  assert.equal(scalePosition(51, SCALE), 100 / 6, "bottom of Moderate: its start");
  assert.ok(Math.abs(scalePosition(52, SCALE) - (1 + 1 / 49) * (100 / 6)) < 1e-9);
  assert.equal(scalePosition(500, SCALE), 100);
});

test("values beyond the band stay on it", () => {
  assert.equal(scalePosition(699, SCALE), 100);
  assert.equal(scalePosition(-3, SCALE), 0);
});

test("monitors sharing an AQI are listed by concentration, then site ID, as the city summary picks", () => {
  const rows = [
    { site_id: "040131003", pm25_ug_m3: 4.0, aqi: 22 },
    { site_id: "040134003", pm25_ug_m3: 9.5, aqi: 52 },
    { site_id: "040139812", pm25_ug_m3: 9.9, aqi: 52 },
    { site_id: "040130019", pm25_ug_m3: 9.5, aqi: 52 },
  ];
  assert.deepEqual(
    sortByConcentration(rows).map((r) => r.site_id),
    ["040139812", "040130019", "040134003", "040131003"],
    "9.5 and 9.9 both give AQI 52: the higher concentration leads, ties go by site ID",
  );
  assert.equal(rows[0].site_id, "040131003", "the input is not reordered");
});

test("a category's colours come from the scale table", () => {
  assert.deepEqual(colorFor("Moderate", SCALE), { color: "#ffff00", textColor: "#000000" });
  assert.equal(colorFor("Not a category", SCALE), null);
});

test("the method paragraph names the forecaster the day's data names", () => {
  assert.equal(
    forecasterText({
      name: "persistence (tomorrow like the last full day)",
      description: "each monitor's forecast is its average PM2.5 over the last complete day",
    }),
    "The forecaster is persistence (tomorrow like the last full day): each monitor's forecast is its average PM2.5 over the last complete day.",
  );
  assert.equal(
    forecasterText({ name: "a temporal convolutional network (TCN)", description: "a network" }),
    "The forecaster is a temporal convolutional network (TCN): a network.",
  );
});

test("a day without a named forecaster names none, never a guessed one", () => {
  assert.equal(forecasterText(undefined), "");
});

test("the page holds no fixed description of any forecaster", () => {
  const html = readFileSync(new URL("../../site/index.html", import.meta.url), "utf8");
  assert.match(html, /<span id="forecaster"><\/span>/);
  assert.doesNotMatch(html, /last complete day|persistence/i);
});

test("a failed load says what happened and what to do", () => {
  assert.match(LOAD_ERROR, /didn't load/);
  assert.match(LOAD_ERROR, /Reload/);
  assert.doesNotMatch(LOAD_ERROR, /sorry/i);
});

const DRIFT = JSON.parse(
  readFileSync(new URL("./fixtures/drift_latest.json", import.meta.url), "utf8"),
);
const QUIET = {
  ...DRIFT,
  columns: DRIFT.columns.map((c) => ({ ...c, drifted: false, distance: 0 })),
  drifted: [],
  flag: false,
};
const SHORT = {
  ...DRIFT,
  status: "short",
  columns: [],
  drifted: [],
  flag: false,
  window: { ...DRIFT.window, days: 5 },
};

test("the drift verdict is read from the public bucket's drift/latest.json", () => {
  assert.equal(DRIFT_KEY, "drift/latest.json");
});

test("a quiet week says no input drifted, with its week and days", () => {
  assert.equal(
    driftVerdict(QUIET),
    "Week ending Monday, 14 December 2026: no input drifted (28 of 28 days of inputs).",
  );
});

test("a drifted week names every drifted input and the count of all", () => {
  assert.equal(
    driftVerdict(DRIFT),
    "Week ending Monday, 14 December 2026: 1 of 3 inputs drifted: temp_mean (28 of 28 days of inputs).",
  );
  const two = { ...DRIFT, drifted: ["temp_mean", "rh_mean"] };
  assert.match(driftVerdict(two), /: 2 of 3 inputs drifted: temp_mean, rh_mean \(/);
});

test("a short week says it wasn't checked, and why", () => {
  assert.equal(
    driftVerdict(SHORT),
    "Week ending Monday, 14 December 2026: not checked, only 5 of 28 days of inputs (it needs 20).",
  );
});

test("every column is a row: distance and threshold to three significant digits", () => {
  assert.deepEqual(driftRows(DRIFT), [
    { column: "pm25_lag1", distance: "0.812", threshold: "1.9", drifted: "No" },
    { column: "temp_mean", distance: "3.2", threshold: "2.75", drifted: "Yes" },
    { column: "rh_mean", distance: "0.0000432", threshold: "0.5", drifted: "No" },
  ]);
});

test("a short week has no column rows", () => {
  assert.deepEqual(driftRows(SHORT), []);
});

test("the notice shown is the data's own", async () => {
  const shown = await loadDrift(async () => DRIFT);
  assert.equal(shown.notice, DRIFT.notice);
  assert.equal(shown.verdict, driftVerdict(DRIFT));
  assert.deepEqual(shown.rows, driftRows(DRIFT));
});

test("a missing or broken drift file shows one line and never fails the page", async () => {
  for (const failure of [new Error("403"), new Error("404"), new SyntaxError("bad JSON")]) {
    const shown = await loadDrift(async () => {
      throw failure;
    });
    assert.deepEqual(shown, { verdict: DRIFT_UNAVAILABLE, rows: [], notice: "" });
  }
  assert.match(DRIFT_UNAVAILABLE, /isn't available/);
});

test("a drift file of another version is not shown as if it were understood", async () => {
  const shown = await loadDrift(async () => ({ ...DRIFT, version: 2 }));
  assert.deepEqual(shown, { verdict: DRIFT_UNAVAILABLE, rows: [], notice: "" });
});

test("the window's length comes from its own dates, across a DST change too", () => {
  assert.equal(windowDays("2026-11-17", "2026-12-14"), 28);
  assert.equal(windowDays("2026-02-15", "2026-03-14"), 28, "spans the 8 March US change");
  assert.equal(windowDays("2026-12-14", "2026-12-14"), 1);
  const longer = { ...DRIFT, window: { ...DRIFT.window, first: "2026-11-10" } };
  assert.match(driftVerdict(longer), /\(28 of 35 days of inputs\)/);
});

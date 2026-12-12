export const DATA_BASE = "https://pm25-forecast-public-65bc08.s3.amazonaws.com/";
export const HISTORY_DAYS = 14;
export const DRIFT_KEY = "drift/latest.json";
export const DRIFT_VERSION = 1;
export const DRIFT_UNAVAILABLE = "This week's input check isn't available yet.";
export const LOAD_ERROR =
  "The forecast data didn't load. Reload the page; if it still fails, the data server may be down.";

/** Where to read the JSON: the public bucket, or a same-site folder for a local preview. */
export function dataBase(search) {
  const asked = new URLSearchParams(search).get("data");
  if (asked && /^\.?\/(?:[\w.-]+\/?)*$/.test(asked) && !/\.\.|\/\//.test(asked)) {
    return asked.endsWith("/") ? asked : `${asked}/`;
  }
  return DATA_BASE;
}

/** "2026-11-21" -> "Saturday, 21 November 2026" (a calendar date, so no time zone shift). */
export function formatDate(isoDate) {
  const [y, m, d] = isoDate.split("-").map(Number);
  return new Intl.DateTimeFormat("en-GB", {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  }).format(new Date(Date.UTC(y, m - 1, d)));
}

/** The forecast's own day, so the heading stays true whenever the page is read. */
export function forecastHeading(isoDate) {
  return `Forecast for ${formatDate(isoDate)}`;
}

/**
 * Who issued the day and what it does, both from the data (names.py's words, #224), so the page
 * never describes one forecaster under another's numbers. A day naming none names none.
 */
export function forecasterText(forecaster) {
  if (!forecaster) return "";
  return `The forecaster is ${forecaster.name}: ${forecaster.description}.`;
}

/** "2026-11-20T12:00:00+00:00" -> "20 Nov 2026, 06:00 Chicago time". */
export function formatIssued(isoUtc) {
  const text = new Intl.DateTimeFormat("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
    timeZone: "America/Chicago",
  }).format(new Date(isoUtc));
  return `${text} Chicago time`;
}

/**
 * Where an AQI sits on the band, in percent. Each of the six categories takes an equal share
 * (as people read the AQI by category, not by number), and the value is placed within its own
 * category's range. Values beyond the band stay at its ends.
 */
export function scalePosition(aqi, scale) {
  const share = 100 / scale.length;
  const i = scale.findIndex((c) => aqi <= c.high);
  if (i === -1) return 100;
  const c = scale[i];
  const within = Math.min(Math.max((aqi - c.low) / (c.high - c.low), 0), 1);
  return (i + within) * share;
}

/**
 * Highest concentration first, the order the city summary uses (two monitors can share an AQI);
 * ties by site ID. Returns a new list.
 */
export function sortByConcentration(monitors) {
  return [...monitors].sort(
    (a, b) => b.pm25_ug_m3 - a.pm25_ug_m3 || a.site_id.localeCompare(b.site_id),
  );
}

/** A category's colours, from the scale table in the data; null for an unknown name. */
export function colorFor(category, scale) {
  const c = scale.find((s) => s.name === category);
  return c ? { color: c.color, textColor: c.text_color } : null;
}

/** One monitor as display strings. */
export function monitorView(m) {
  return {
    name: m.site_name,
    pm25: `${m.pm25_ug_m3.toFixed(1)} µg/m³`,
    aqi: String(m.aqi),
    category: m.category,
    color: m.color,
    textColor: m.text_color,
  };
}

export const MAP_VERSION = 3;
export const INSET_COUNTY = "021";
export const SCALE_STEPS_KM = [1, 2, 5, 10, 20, 50];
export const MAP_MARGIN_KM = 5;
const KM_PER_DEGREE = 111.32;
const DOT_RADIUS = 11;
const MAP_PAD = DOT_RADIUS + 8;
const SCALE_ROOM = 30;
const SVG_NS = "http://www.w3.org/2000/svg";

/** The map needs each monitor's place, which latest.json carries from version 3 (D-097). */
export function showsMap(latest) {
  return (latest.version ?? 0) >= MAP_VERSION;
}

/** Each forecast monitor's row number in the table, 1 = highest (D-101). */
export function mapRanks(forecasts) {
  return new Map(sortByConcentration(forecasts).map((m, i) => [m.site_id, i + 1]));
}

/**
 * Every monitor as a map point, split into the metro view and the inset. The inset holds
 * Pinal County's monitors, found by the county in the AQS site ID (state, county, site). A
 * monitor without a forecast has no rank and no colour (D-101).
 */
export function mapPoints(latest) {
  const ranks = mapRanks(latest.forecasts);
  const point = (m, forecast) => ({
    siteId: m.site_id,
    name: m.site_name,
    lat: m.lat,
    lon: m.lon,
    rank: forecast ? ranks.get(m.site_id) : null,
    pm25: forecast ? m.pm25_ug_m3 : null,
    aqi: forecast ? m.aqi : null,
    category: forecast ? m.category : null,
    color: forecast ? m.color : null,
    textColor: forecast ? m.text_color : null,
  });
  const all = [
    ...latest.forecasts.map((m) => point(m, true)),
    ...latest.no_forecast.map((m) => point(m, false)),
  ];
  const inInset = (p) => p.siteId.slice(2, 5) === INSET_COUNTY;
  return { metro: all.filter((p) => !inInset(p)), inset: all.filter(inInset) };
}

const roundPx = (v) => Math.round(v * 100) / 100;

/**
 * Points placed in a box `width` wide, north up, one scale both ways: a flat projection at the
 * points' middle latitude, true to within a fraction of a percent over a metro area. The
 * east-west span, plus `marginKm` of ground on every side (#296), fills the width inside `pad`;
 * the height follows. `toXY` places any longitude and latitude the same way.
 */
export function project(points, width, pad, marginKm = 0) {
  const lats = points.map((p) => p.lat);
  const lons = points.map((p) => p.lon);
  const top = Math.max(...lats);
  const west = Math.min(...lons);
  const midLat = ((top + Math.min(...lats)) / 2) * (Math.PI / 180);
  const kmX = KM_PER_DEGREE * Math.cos(midLat);
  const spanX = (Math.max(...lons) - west) * kmX;
  const spanY = (top - Math.min(...lats)) * KM_PER_DEGREE;
  const pxPerKm = (width - 2 * pad) / (spanX + 2 * marginKm || 1);
  const edge = pad + marginKm * pxPerKm;
  const toXY = (lon, lat) => [
    roundPx(edge + (lon - west) * kmX * pxPerKm),
    roundPx(edge + (top - lat) * KM_PER_DEGREE * pxPerKm),
  ];
  return {
    points: points.map((p) => {
      const [x, y] = toXY(p.lon, p.lat);
      return { ...p, x, y };
    }),
    height: roundPx(spanY * pxPerKm + 2 * edge),
    kmPerPx: 1 / pxPerKm,
    toXY,
  };
}

export const BASEMAP_VERSION = 1;
export const BASEMAP_MAX_BYTES = 64 * 1024;
export const BASEMAP_FILE = "basemap.json";
const LABEL_CLEAR = DOT_RADIUS + 3;

/**
 * The page's own basemap file (#296), from `get()`. Any failure, or a file of another version
 * or shape, gives null: the map is drawn without a background, never held up by it.
 */
export async function loadBasemap(get) {
  try {
    const basemap = await get();
    if (basemap.version !== BASEMAP_VERSION) throw new Error("version");
    for (const layer of ["counties", "freeways", "places"]) {
      if (!Array.isArray(basemap[layer])) throw new Error(layer);
    }
    return basemap;
  } catch {
    return null;
  }
}

/** Lines of [lon, lat] as one SVG path: each line a move, then straight runs. */
export function pathData(lines, toXY) {
  return lines
    .map((line) =>
      line
        .map(([lon, lat], i) => {
          const [x, y] = toXY(lon, lat);
          return `${i === 0 ? "M" : "L"}${x} ${y}`;
        })
        .join(""),
    )
    .join("");
}

/**
 * The labels that fit, in the order given, each at its point or else a line above or below
 * it: wholly inside the box, at least `clear` pixels from every mark's centre, and not
 * overlapping a label already kept (#296). A kept label carries the `y` it was given.
 */
export function placeLabels(labels, marks, box, clear) {
  const kept = [];
  const rect = (l) => ({
    left: l.x - l.width / 2,
    right: l.x + l.width / 2,
    top: l.y - l.height / 2,
    bottom: l.y + l.height / 2,
  });
  const inBox = (r) => r.left >= 0 && r.top >= 0 && r.right <= box.width && r.bottom <= box.height;
  const nearMark = (r) =>
    marks.some((m) => {
      const dx = Math.max(r.left - m.x, 0, m.x - r.right);
      const dy = Math.max(r.top - m.y, 0, m.y - r.bottom);
      return Math.hypot(dx, dy) < clear;
    });
  const overlaps = (a, b) =>
    a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
  for (const label of labels) {
    const fits = [0, -label.height, label.height]
      .map((shift) => ({ ...label, y: label.y + shift }))
      .find((l) => {
        const r = rect(l);
        return inBox(r) && !nearMark(r) && !kept.some((k) => overlaps(r, rect(k)));
      });
    if (fits) kept.push(fits);
  }
  return kept;
}

/** The longest round length whose bar fits in `maxPx`; the shortest if none does. */
export function scaleBar(kmPerPx, maxPx) {
  const fits = SCALE_STEPS_KM.filter((km) => km / kmPerPx <= maxPx);
  const km = fits.length > 0 ? fits[fits.length - 1] : SCALE_STEPS_KM[0];
  return { km, px: km / kmPerPx };
}

/** The newest days of history for the table, newest first. */
export function historyRows(history, limit = HISTORY_DAYS) {
  return history.days.slice(0, limit).map((day) => ({
    date: formatDate(day.forecast_date),
    aqi: String(day.city.aqi),
    category: day.city.category,
  }));
}

const SIGNIFICANT = new Intl.NumberFormat("en-US", {
  maximumSignificantDigits: 3,
  useGrouping: false,
});

/** The calendar days from `first` to `last`, both counted: the check's window, from the data. */
export function windowDays(first, last) {
  const day = (iso) => {
    const [y, m, d] = iso.split("-").map(Number);
    return Date.UTC(y, m - 1, d);
  };
  return Math.round((day(last) - day(first)) / 86_400_000) + 1;
}

/**
 * The weekly input check in one sentence (D-086, D-088): its week, what drifted, and how many
 * days of inputs it had; a short week says it wasn't checked.
 */
export function driftVerdict(drift) {
  const head = `Week ending ${formatDate(drift.run_day)}`;
  const w = drift.window;
  const span = windowDays(w.first, w.last);
  if (drift.status === "short") {
    return `${head}: not checked, only ${w.days} of ${span} days of inputs (it needs ${w.min_days}).`;
  }
  const days = `(${w.days} of ${span} days of inputs)`;
  if (drift.drifted.length === 0) return `${head}: no input drifted ${days}.`;
  const count = `${drift.drifted.length} of ${drift.columns.length} inputs drifted`;
  return `${head}: ${count}: ${drift.drifted.join(", ")} ${days}.`;
}

/** Every checked input as display strings; a short week has none. */
export function driftRows(drift) {
  return drift.columns.map((c) => ({
    column: c.column,
    distance: SIGNIFICANT.format(c.distance),
    threshold: SIGNIFICANT.format(c.threshold),
    drifted: c.drifted ? "Yes" : "No",
  }));
}

/**
 * The panel's content from `get()`, which reads drift/latest.json. Any failure, or a file of a
 * version this page doesn't know, shows one line instead: the forecast never waits on it.
 */
export async function loadDrift(get) {
  try {
    const drift = await get();
    if (drift.version !== DRIFT_VERSION) throw new Error("version");
    return { verdict: driftVerdict(drift), rows: driftRows(drift), notice: drift.notice };
  } catch {
    return { verdict: DRIFT_UNAVAILABLE, rows: [], notice: "" };
  }
}

export const TRACK_KEY = "track.json";
export const TRACK_VERSION = 1;
export const TRACK_SHOWN_DAYS = 60;
export const TRACK_UNAVAILABLE = "The track record isn't available yet.";
export const LAUNCH_METHOD = "persistence";
export const TRACK_LINES = [
  { key: "issued", name: "Issued forecast" },
  { key: "persistence", name: "Persistence" },
  { key: "cams", name: "CAMS" },
  { key: "climatology", name: "Climatology" },
];
export const LAUNCH_KEY = "Persistence issued";
export const FORECAST_KEY = [
  { mark: "key-line issued", text: "Forecast, city mean" },
  { mark: "key-line measured", text: "Measured, city mean" },
  { mark: "key-bar", text: "The day's mean error" },
  { mark: "key-band", text: LAUNCH_KEY },
];

/** The rolling chart's key: each line by its one name (TRACK_LINES), then the band. */
export function rollingKey() {
  return [
    ...TRACK_LINES.map(({ key, name }) => ({
      mark: `key-line ${key}`,
      text: key === "issued" ? `${name} (model days only)` : name,
    })),
    { mark: "key-band", text: LAUNCH_KEY },
  ];
}
const DATE_LABEL_PX = 48;
const DATE_STEPS = [1, 2, 7, 14, 28, 56];

function isoOffset(isoDate, days) {
  const [y, m, d] = isoDate.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d + days)).toISOString().slice(0, 10);
}

/** "2026-12-01" -> "1 Dec", or "1 Dec 2026" with the year: a calendar date, never shifted. */
export function shortDate(isoDate, withYear = false) {
  const [y, m, d] = isoDate.split("-").map(Number);
  return new Intl.DateTimeFormat("en-GB", {
    day: "numeric",
    month: "short",
    ...(withYear ? { year: "numeric" } : {}),
    timeZone: "UTC",
  }).format(new Date(Date.UTC(y, m - 1, d)));
}

/**
 * track.json from `get()`, at the version this page knows (D-097). Any failure, or another
 * version or shape, gives null: the track section says so, and the rest of the page is shown.
 */
export async function loadTrack(get) {
  try {
    const track = await get();
    if (track.version !== TRACK_VERSION) throw new Error("version");
    if (!Array.isArray(track.days) || !Array.isArray(track.rolling)) throw new Error("shape");
    return track;
  } catch {
    return null;
  }
}

/**
 * The latest `limit` calendar days, ending at the last scored day (D-103), with the days and
 * rolling points inside them; null when no day is scored. A day not scored stays a gap.
 */
export function shownTrack(track, limit = TRACK_SHOWN_DAYS) {
  if (track.days.length === 0) return null;
  const last = track.days[track.days.length - 1].day;
  const first = isoOffset(last, 1 - limit);
  const inside = (d) => d.day >= first && d.day <= last;
  return {
    first,
    last,
    span: limit,
    days: track.days.filter(inside),
    rolling: track.rolling.filter(inside),
  };
}

/** The days from `first` to `day`, so `first` is 0. */
export function dayOffset(first, day) {
  return windowDays(first, day) - 1;
}

/** Each run of consecutive persistence-issued days, as its first and last day (D-044, D-103). */
export function launchRuns(days) {
  const runs = [];
  let open = null;
  for (const d of days) {
    if (d.method !== LAUNCH_METHOD) {
      open = null;
      continue;
    }
    if (open && isoOffset(open.last, 1) === d.day) {
      open.last = d.day;
    } else {
      open = { first: d.day, last: d.day };
      runs.push(open);
    }
  }
  return runs;
}

/**
 * Each forecaster's rolling MAE as line segments. A segment breaks at a missing day, a change
 * of forecaster or a missing value, so no line joins across a gap. The issued line is drawn on
 * model days only: on a persistence-issued day it would be persistence's own line (D-103).
 */
export function rollingLines(rolling) {
  const lines = {};
  for (const { key } of TRACK_LINES) {
    const segments = [];
    let prev = null;
    for (const p of rolling) {
      const mae = p.mae[key];
      const shown = mae !== null && !(key === "issued" && p.method === LAUNCH_METHOD);
      if (!shown) {
        prev = null;
        continue;
      }
      const joined = prev && prev.method === p.method && isoOffset(prev.day, 1) === p.day;
      const at = { day: p.day, mae, monitorDays: p.monitor_days };
      if (joined) segments[segments.length - 1].push(at);
      else segments.push([at]);
      prev = p;
    }
    lines[key] = segments;
  }
  return lines;
}

/**
 * Why the rolling lines stop, when they do: the last scored day has no 7-day point yet, because
 * its forecaster's run is shorter than the window (D-097's restart). Empty otherwise.
 */
export function rollingNote(shown) {
  const lastDay = shown.days[shown.days.length - 1];
  let start = shown.days.length - 1;
  while (start > 0 && shown.days[start - 1].method === lastDay.method) start -= 1;
  const runStart = shown.days[start].day;
  if (shown.rolling.some((p) => p.day >= runStart && p.method === lastDay.method)) return "";
  const earliest = shortDate(isoOffset(runStart, 6));
  if (start === 0 && shown.rolling.length === 0) {
    return `The first 7-day point needs 7 scored days (${earliest} at the earliest).`;
  }
  return (
    `Each line restarts when the issued forecaster changes, as it did on ${shortDate(runStart)}; ` +
    `the next 7-day point needs 7 scored days from then (${earliest} at the earliest).`
  );
}

/**
 * The Copernicus licence's notice (v1.2, 5.1.2) for the years of the days CAMS was compared on
 * (any common monitor-day); empty if none, as CAMS then appears nowhere on the page.
 */
export function copernicusNotice(track) {
  const years = track.days.filter((d) => d.common > 0).map((d) => d.day.slice(0, 4));
  if (years.length === 0) return "";
  const first = years[0];
  const last = years[years.length - 1];
  const span = first === last ? first : `${first}–${last}`;
  return `Contains modified Copernicus Atmosphere Monitoring Service information ${span}`;
}

const oneDecimal = (v) => (v === null ? "—" : v.toFixed(1));

/** The forecast chart's numbers, newest first. */
export function forecastRows(shown) {
  return [...shown.days].reverse().map((d) => ({
    date: shortDate(d.day, true),
    forecast: oneDecimal(d.forecast_mean),
    actual: oneDecimal(d.actual_mean),
    mae: oneDecimal(d.mae),
    monitors: String(d.monitors),
    issuedBy: d.method === LAUNCH_METHOD ? "Persistence" : "Model",
  }));
}

/** The rolling chart's numbers, newest first; the issued column is blank where the chart is. */
export function rollingRows(shown) {
  return [...shown.rolling].reverse().map((p) => ({
    date: shortDate(p.day, true),
    issued: p.method === LAUNCH_METHOD ? "—" : oneDecimal(p.mae.issued),
    persistence: oneDecimal(p.mae.persistence),
    cams: oneDecimal(p.mae.cams),
    climatology: oneDecimal(p.mae.climatology),
    monitorDays: String(p.monitor_days),
  }));
}

function launchText(days) {
  const runs = launchRuns(days).map((r) =>
    r.first === r.last
      ? `on ${shortDate(r.first)}`
      : `from ${shortDate(r.first)} to ${shortDate(r.last)}`,
  );
  return runs.length === 0 ? "" : ` Persistence was issued ${runs.join("; ")}.`;
}

/** Each chart's one-line spoken summary: what it shows, over which days. */
export function trackSummaries(shown) {
  const launch = launchText(shown.days);
  const tail = `${launch} The numbers are in the table below.`;
  const span = (items, noun) =>
    `${items.length} ${noun} from ${shortDate(items[0].day)} to ${shortDate(items[items.length - 1].day, true)}.`;
  const rolling =
    shown.rolling.length === 0 ? "no 7-day point yet." : span(shown.rolling, "points");
  return {
    forecast:
      "Chart of the forecast against measured PM2.5, as city means, and each day's mean error: " +
      span(shown.days, "scored days") +
      tail,
    rolling: `Chart of the 7-day mean error of the issued forecast and three baselines: ${rolling}${tail}`,
  };
}

/** A value axis from 0 to a round step at or above `max`, about five steps. */
export function axisTicks(max) {
  if (!(max > 0)) return [0, 1];
  const raw = max / 5;
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((s) => s * magnitude).find((s) => s >= raw);
  const count = Math.ceil(max / step - 1e-9);
  return Array.from({ length: count + 1 }, (_, i) => Number((i * step).toPrecision(12)));
}

/** Which day offsets get a date label: the shortest step that leaves room for each label. */
export function dateTicks(span, width) {
  const step =
    DATE_STEPS.find((s) => (s / span) * width >= DATE_LABEL_PX) ??
    DATE_STEPS[DATE_STEPS.length - 1];
  const ticks = [];
  for (let i = 0; i < span; i += step) ticks.push(i);
  return ticks;
}

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function chip(category, scale) {
  const node = el("span", category, "chip");
  const colors = colorFor(category, scale);
  if (colors) {
    node.style.backgroundColor = colors.color;
    node.style.color = colors.textColor;
  }
  return node;
}

function renderScale(latest) {
  const band = document.getElementById("band");
  band.replaceChildren();
  for (const c of latest.aqi_scale) {
    const segment = el("span", undefined, "segment");
    segment.style.backgroundColor = c.color;
    band.append(segment);
  }
  const marker = el("span", undefined, "marker");
  marker.style.left = `${scalePosition(latest.city.aqi, latest.aqi_scale)}%`;
  band.append(marker);
  band.setAttribute(
    "aria-label",
    `AQI scale from Good to Hazardous. The forecast, ${latest.city.aqi}, is ${latest.city.category}.`,
  );

  const legend = document.getElementById("legend");
  legend.replaceChildren();
  for (const c of latest.aqi_scale) {
    const item = el("li");
    const swatch = el("span", undefined, "swatch");
    swatch.style.backgroundColor = c.color;
    item.append(swatch, `${c.name} (${c.low}–${c.high === 500 ? "500+" : c.high})`);
    legend.append(item);
  }
}

function renderLatest(latest) {
  const city = monitorView(latest.city);
  document.getElementById("forecast-heading").textContent = forecastHeading(latest.forecast_date);
  document.getElementById("city-answer").textContent = `${city.category}, AQI ${city.aqi}`;
  document.getElementById("city-basis").textContent =
    `Highest of ${latest.forecasts.length} monitors: ${city.name}, ${city.pm25} (24-hour mean).`;
  renderScale(latest);
  document.getElementById("issued").textContent = formatIssued(latest.issued_at_utc);
  document.getElementById("aqi-source").textContent = latest.aqi_source;
  document.getElementById("forecaster").textContent = forecasterText(latest.forecaster);

  const rows = document.getElementById("monitors");
  rows.replaceChildren();
  const ranks = mapRanks(latest.forecasts);
  for (const m of sortByConcentration(latest.forecasts)) {
    const v = monitorView(m);
    const tr = el("tr");
    tr.append(el("td", String(ranks.get(m.site_id)), "num"));
    const bar = el("td", undefined, "bar-cell");
    const track = el("span", undefined, "track");
    const fill = el("span", undefined, "fill");
    fill.style.width = `${scalePosition(m.aqi, latest.aqi_scale)}%`;
    fill.style.backgroundColor = v.color;
    track.append(fill);
    bar.append(track);
    const cat = el("td");
    cat.append(chip(v.category, latest.aqi_scale));
    tr.append(el("td", v.name), el("td", v.pm25, "num"), el("td", v.aqi, "num"), bar, cat);
    rows.append(tr);
  }
  const missing = document.getElementById("no-forecast");
  missing.replaceChildren();
  for (const m of latest.no_forecast) {
    missing.append(el("li", `${m.site_name}: not enough hours yesterday for a forecast.`));
  }
  missing.hidden = latest.no_forecast.length === 0;
}

function svg(tag, attributes = {}) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, String(value));
  return node;
}

function markTitle(p) {
  if (p.rank === null) return `${p.name}: no forecast today`;
  return `${p.rank}. ${p.name}: ${p.pm25.toFixed(1)} µg/m³, AQI ${p.aqi}, ${p.category}`;
}

function mark(p) {
  const group = svg("g", { class: "mark", "data-site": p.siteId });
  const title = svg("title");
  title.textContent = markTitle(p);
  const circle = svg("circle", { cx: p.x, cy: p.y, r: DOT_RADIUS });
  group.append(title, circle);
  if (p.rank === null) {
    circle.setAttribute("class", "ring");
    return group;
  }
  circle.setAttribute("class", "dot");
  circle.style.fill = p.color;
  const number = svg("text", { x: p.x, y: p.y, dy: "0.35em", class: "rank" });
  number.style.fill = p.textColor;
  number.textContent = String(p.rank);
  group.append(number);
  return group;
}

function background(panel, basemap, placed) {
  const layer = svg("g", { class: "basemap", "aria-hidden": "true" });
  panel.append(layer);
  if (basemap === null) return layer;
  for (const c of basemap.counties) {
    layer.append(
      svg("path", { class: "county", "data-county": c.county, d: pathData(c.rings, placed.toXY) }),
    );
  }
  for (const f of basemap.freeways) {
    layer.append(svg("path", { class: "freeway", d: pathData(f.lines, placed.toXY) }));
  }
  const labels = basemap.places.map((p) => {
    const [x, y] = placed.toXY(p.at[0], p.at[1]);
    const text = svg("text", { class: "place", x, y, dy: "0.35em" });
    text.textContent = p.name;
    layer.append(text);
    const box = text.getBBox();
    return { name: p.name, x, y, width: box.width, height: box.height, text };
  });
  const kept = placeLabels(
    labels,
    placed.points,
    { width: Number(panel.getAttribute("width")), height: placed.height },
    LABEL_CLEAR,
  );
  for (const l of labels) {
    const at = kept.find((k) => k.name === l.name);
    if (at) l.text.setAttribute("y", String(at.y));
    else l.text.remove();
  }
  return layer;
}

function drawPanel(panel, points, width, withNorth, basemap) {
  const placed = project(points, width, MAP_PAD, MAP_MARGIN_KM);
  const height = placed.height + SCALE_ROOM;
  panel.setAttribute("viewBox", `0 0 ${width} ${height}`);
  panel.setAttribute("width", String(width));
  panel.setAttribute("height", String(height));
  const marks = [...placed.points].sort(
    (a, b) => (b.rank ?? Number.POSITIVE_INFINITY) - (a.rank ?? Number.POSITIVE_INFINITY),
  );
  const bar = scaleBar(placed.kmPerPx, width / 4);
  const y = height - 12;
  const scale = svg("g", { class: "scale-bar" });
  const barPath = `M${MAP_PAD} ${y - 5}v5h${roundPx(bar.px)}v-5`;
  scale.append(svg("path", { class: "halo", d: barPath }), svg("path", { d: barPath }));
  const label = svg("text", { x: roundPx(MAP_PAD + bar.px + 6), y, dy: "0.1em" });
  label.textContent = `${bar.km} km`;
  scale.append(label);
  panel.replaceChildren();
  background(panel, basemap, placed);
  panel.append(...marks.map(mark), scale);
  if (withNorth) {
    const north = svg("g", { class: "north" });
    const arrow = `M${width - 16} 6l6 12h-12z`;
    north.append(svg("path", { class: "halo", d: arrow }), svg("path", { d: arrow }));
    const n = svg("text", { x: width - 16, y: 32 });
    n.textContent = "N";
    north.append(n);
    panel.append(north);
  }
}

function renderMap(latest, basemap) {
  const section = document.getElementById("map-section");
  section.hidden = !showsMap(latest);
  if (section.hidden) return () => {};
  const { metro, inset } = mapPoints(latest);
  const metroPanel = document.getElementById("map-metro");
  const insetPanel = document.getElementById("map-inset");
  metroPanel.setAttribute(
    "aria-label",
    `Map of the ${metro.length} monitors in the Phoenix area, numbered as in the table above.`,
  );
  insetPanel.setAttribute(
    "aria-label",
    `Map of the ${inset.length} monitors in Pinal County, numbered as in the table above.`,
  );
  document.getElementById("map-ring-key").hidden = latest.no_forecast.length === 0;
  const credit = document.getElementById("map-credit");
  credit.textContent = basemap ? `Freeways (grey) and city names: ${basemap.credit}.` : "";
  credit.hidden = basemap === null;
  const figure = document.getElementById("map");
  let drawn = 0;
  return () => {
    const width = Math.floor(figure.clientWidth);
    if (width <= 0 || width === drawn) return;
    drawn = width;
    drawPanel(metroPanel, metro, width, true, basemap);
    drawPanel(insetPanel, inset, width - 2, false, basemap);
  };
}

const CHART_LEFT = 34;
const CHART_RIGHT = 8;
const CHART_LABEL = 16;
const CHART_DATES = 22;
const FORECAST_TOP = 150;
const FORECAST_GAP = 30;
const FORECAST_BOTTOM = 64;
const ROLLING_HEIGHT = 170;
const BAR_SHARE = 0.6;
const SINGLE_DOT = 2.5;

/** The chart's x placement: each calendar day of the window is one equal column. */
function columns(shown, width) {
  const step = (width - CHART_LEFT - CHART_RIGHT) / shown.span;
  return {
    step,
    centre: (day) => roundPx(CHART_LEFT + (dayOffset(shown.first, day) + 0.5) * step),
    left: (day) => roundPx(CHART_LEFT + dayOffset(shown.first, day) * step),
  };
}

/** Runs of consecutive days with a value of `key`, as [{day, value}]. */
function daySegments(days, key) {
  const segments = [];
  let prev = null;
  for (const d of days) {
    if (d[key] === null) {
      prev = null;
      continue;
    }
    const at = { day: d.day, value: d[key] };
    if (prev && isoOffset(prev, 1) === d.day) segments[segments.length - 1].push(at);
    else segments.push([at]);
    prev = d.day;
  }
  return segments;
}

function linePart(segment, name, x, y) {
  const days = segment.map((p) => p.day).join(",");
  if (segment.length === 1) {
    return svg("circle", {
      class: `series ${name}`,
      "data-line": name,
      "data-days": days,
      cx: x(segment[0].day),
      cy: y(segment[0].value),
      r: SINGLE_DOT,
    });
  }
  const d = segment
    .map((p, i) => `${i === 0 ? "M" : "L"}${x(p.day)} ${roundPx(y(p.value))}`)
    .join("");
  return svg("path", { class: `series ${name}`, "data-line": name, "data-days": days, d });
}

/** A value axis on [top, top + height]: grid lines, labels, and its unit above. */
function valueAxis(group, ticks, top, height, width, unit) {
  const max = ticks[ticks.length - 1];
  const y = (v) => top + height - (v / max) * height;
  for (const t of ticks) {
    group.append(
      svg("line", {
        class: t === 0 ? "baseline" : "grid",
        x1: CHART_LEFT,
        x2: width - CHART_RIGHT,
        y1: roundPx(y(t)),
        y2: roundPx(y(t)),
      }),
    );
    const label = svg("text", {
      class: "value",
      x: CHART_LEFT - 4,
      y: roundPx(y(t)),
      dy: "0.35em",
    });
    label.textContent = String(t);
    group.append(label);
  }
  const title = svg("text", { class: "unit", x: CHART_LEFT, y: top - 6 });
  title.textContent = unit;
  group.append(title);
  return y;
}

function launchBands(group, shown, col, top, bottom) {
  for (const run of launchRuns(shown.days)) {
    group.append(
      svg("rect", {
        class: "launch",
        "data-first": run.first,
        "data-last": run.last,
        x: col.left(run.first),
        y: top,
        width: roundPx(col.left(run.last) + col.step - col.left(run.first)),
        height: bottom - top,
      }),
    );
  }
}

function dateAxis(group, shown, col, width, y) {
  for (const offset of dateTicks(shown.span, width - CHART_LEFT - CHART_RIGHT)) {
    const day = isoOffset(shown.first, offset);
    const label = svg("text", { class: "date", x: col.centre(day), y });
    label.textContent = shortDate(day);
    group.append(label);
  }
}

function hitColumns(group, items, col, top, bottom, describe) {
  for (const item of items) {
    const hit = svg("rect", {
      class: "hit",
      "data-day": item.day,
      x: col.left(item.day),
      y: top,
      width: roundPx(col.step),
      height: bottom - top,
    });
    const title = svg("title");
    title.textContent = describe(item);
    hit.append(title);
    group.append(hit);
  }
}

function startChart(panel, width, height) {
  panel.setAttribute("viewBox", `0 0 ${width} ${height}`);
  panel.setAttribute("width", String(width));
  panel.setAttribute("height", String(height));
  panel.replaceChildren();
  return panel;
}

function describeDay(d) {
  const by = d.method === LAUNCH_METHOD ? "persistence" : "the model";
  return (
    `${shortDate(d.day, true)}: forecast ${oneDecimal(d.forecast_mean)}, measured ` +
    `${oneDecimal(d.actual_mean)} µg/m³ (city means); mean error ${oneDecimal(d.mae)} over ` +
    `${d.monitors} monitors; issued by ${by}`
  );
}

function describePoint(p) {
  const values = TRACK_LINES.filter(
    ({ key }) => p.mae[key] !== null && !(key === "issued" && p.method === LAUNCH_METHOD),
  ).map(({ key, name }) => `${name} ${oneDecimal(p.mae[key])}`);
  return (
    `7 days to ${shortDate(p.day, true)}: ${values.join(", ")} µg/m³, ` +
    `over ${p.monitor_days} monitor-days`
  );
}

function drawForecastChart(panel, shown, width) {
  const bottomTop = CHART_LABEL + FORECAST_TOP + FORECAST_GAP;
  const height = bottomTop + FORECAST_BOTTOM + CHART_DATES;
  startChart(panel, width, height);
  const col = columns(shown, width);
  const back = svg("g", { "aria-hidden": "true" });
  panel.append(back);
  launchBands(back, shown, col, CHART_LABEL, bottomTop + FORECAST_BOTTOM);
  const means = shown.days
    .flatMap((d) => [d.forecast_mean, d.actual_mean])
    .filter((v) => v !== null);
  const y = valueAxis(
    back,
    axisTicks(Math.max(...means)),
    CHART_LABEL,
    FORECAST_TOP,
    width,
    "PM2.5, µg/m³",
  );
  const maes = shown.days.map((d) => d.mae).filter((v) => v !== null);
  const ticks = axisTicks(Math.max(...maes));
  const yErr = valueAxis(back, ticks, bottomTop, FORECAST_BOTTOM, width, "Mean error, µg/m³");
  const barWidth = Math.max(col.step * BAR_SHARE, 1);
  for (const d of shown.days) {
    if (d.mae === null) continue;
    const top = roundPx(yErr(d.mae));
    back.append(
      svg("rect", {
        class: "bar",
        x: roundPx(col.centre(d.day) - barWidth / 2),
        y: top,
        width: roundPx(barWidth),
        height: roundPx(bottomTop + FORECAST_BOTTOM - top),
      }),
    );
  }
  for (const [key, name] of [
    ["actual_mean", "measured"],
    ["forecast_mean", "issued"],
  ]) {
    for (const segment of daySegments(shown.days, key)) {
      back.append(linePart(segment, name, col.centre, y));
    }
  }
  dateAxis(back, shown, col, width, height - 6);
  hitColumns(panel, shown.days, col, CHART_LABEL, bottomTop + FORECAST_BOTTOM, describeDay);
}

function drawRollingChart(panel, shown, width) {
  const height = CHART_LABEL + ROLLING_HEIGHT + CHART_DATES;
  startChart(panel, width, height);
  const col = columns(shown, width);
  const back = svg("g", { "aria-hidden": "true" });
  panel.append(back);
  const bottom = CHART_LABEL + ROLLING_HEIGHT;
  launchBands(back, shown, col, CHART_LABEL, bottom);
  const lines = rollingLines(shown.rolling);
  const values = Object.values(lines).flatMap((segments) => segments.flat().map((p) => p.mae));
  const y = valueAxis(
    back,
    axisTicks(Math.max(0, ...values)),
    CHART_LABEL,
    ROLLING_HEIGHT,
    width,
    "Mean error, µg/m³",
  );
  for (const { key } of [...TRACK_LINES].reverse()) {
    for (const segment of lines[key]) {
      back.append(
        linePart(
          segment.map((p) => ({ day: p.day, value: p.mae })),
          key,
          col.centre,
          y,
        ),
      );
    }
  }
  dateAxis(back, shown, col, width, height - 6);
  hitColumns(panel, shown.rolling, col, CHART_LABEL, bottom, describePoint);
}

function fillRows(id, rows, keys) {
  const body = document.getElementById(id);
  body.replaceChildren();
  for (const row of rows) {
    const tr = el("tr");
    keys.forEach((key, i) => {
      tr.append(el("td", row[key], i === 0 || key === "issuedBy" ? undefined : "num"));
    });
    body.append(tr);
  }
}

function fillKey(id, items) {
  const list = document.getElementById(id);
  list.replaceChildren();
  for (const item of items) {
    const li = el("li");
    li.append(el("span", undefined, item.mark), item.text);
    list.append(li);
  }
}

function fillRollingHead() {
  const head = document.getElementById("track-rolling-head");
  const names = ["7 days to", ...TRACK_LINES.map((l) => l.name), "Monitor-days"];
  head.replaceChildren(
    ...names.map((name, i) => {
      const th = el("th", name, i === 0 ? undefined : "num");
      th.scope = "col";
      return th;
    }),
  );
}

function renderTrack(track) {
  const shown = track === null ? null : shownTrack(track);
  const unavailable = document.getElementById("track-unavailable");
  const charts = document.getElementById("track-charts");
  unavailable.textContent = shown === null ? TRACK_UNAVAILABLE : "";
  unavailable.hidden = shown !== null;
  charts.hidden = shown === null;
  document.getElementById("rolling-section").hidden = shown === null;
  if (shown === null) return () => {};
  fillKey("track-forecast-key", FORECAST_KEY);
  fillKey("track-rolling-key", rollingKey());
  fillRollingHead();
  const forecastPanel = document.getElementById("track-forecast");
  const rollingPanel = document.getElementById("track-rolling");
  const summaries = trackSummaries(shown);
  forecastPanel.setAttribute("aria-label", summaries.forecast);
  rollingPanel.setAttribute("aria-label", summaries.rolling);
  fillRows("track-forecast-rows", forecastRows(shown), [
    "date",
    "forecast",
    "actual",
    "mae",
    "monitors",
    "issuedBy",
  ]);
  fillRows("track-rolling-rows", rollingRows(shown), [
    "date",
    "issued",
    "persistence",
    "cams",
    "climatology",
    "monitorDays",
  ]);
  const note = document.getElementById("track-rolling-note");
  note.textContent = rollingNote(shown);
  note.hidden = note.textContent === "";
  const notice = copernicusNotice(track);
  document.getElementById("track-notice").textContent = notice;
  document.getElementById("track-credit").hidden = notice === "";
  let drawn = 0;
  return () => {
    const width = Math.floor(charts.clientWidth);
    if (width <= 0 || width === drawn) return;
    drawn = width;
    drawForecastChart(forecastPanel, shown, width);
    drawRollingChart(rollingPanel, shown, width);
  };
}

function renderHistory(history, scale) {
  const rows = document.getElementById("history");
  rows.replaceChildren();
  for (const h of historyRows(history)) {
    const tr = el("tr");
    const cell = el("td");
    cell.append(chip(h.category, scale));
    tr.append(el("td", h.date), el("td", h.aqi, "num"), cell);
    rows.append(tr);
  }
}

function renderDrift(shown) {
  document.getElementById("drift-verdict").textContent = shown.verdict;
  const rows = document.getElementById("drift-columns");
  rows.replaceChildren();
  for (const r of shown.rows) {
    const tr = el("tr", undefined, r.drifted === "Yes" ? "drifted" : undefined);
    const name = el("td");
    name.append(el("code", r.column));
    tr.append(name, el("td", r.distance, "num"), el("td", r.threshold, "num"), el("td", r.drifted));
    rows.append(tr);
  }
  document.getElementById("drift-table").hidden = shown.rows.length === 0;
  const notice = document.getElementById("drift-notice");
  notice.textContent = shown.notice;
  notice.hidden = shown.notice === "";
}

async function getJson(url) {
  const response = await fetch(url, { cache: "no-cache" });
  if (!response.ok) throw new Error(`${response.status}`);
  return response.json();
}

async function main() {
  const base = dataBase(window.location.search);
  const status = document.getElementById("status");
  try {
    const [latest, history, drift, basemap, track] = await Promise.all([
      getJson(`${base}latest.json`),
      getJson(`${base}history.json`),
      loadDrift(() => getJson(`${base}${DRIFT_KEY}`)),
      loadBasemap(() => getJson(BASEMAP_FILE)),
      loadTrack(() => getJson(`${base}${TRACK_KEY}`)),
    ]);
    renderLatest(latest);
    const drawMap = renderMap(latest, basemap);
    renderHistory(history, latest.aqi_scale);
    const drawTrack = renderTrack(track);
    renderDrift(drift);
    status.hidden = true;
    document.getElementById("content").hidden = false;
    drawMap();
    drawTrack();
    new ResizeObserver(drawMap).observe(document.getElementById("map"));
    new ResizeObserver(drawTrack).observe(document.getElementById("track-charts"));
  } catch {
    status.textContent = LOAD_ERROR;
  }
}

if (typeof document !== "undefined") {
  main();
}

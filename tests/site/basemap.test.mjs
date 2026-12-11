import assert from "node:assert/strict";
import { readFileSync, statSync } from "node:fs";
import { test } from "node:test";

import {
  BASEMAP_MAX_BYTES,
  BASEMAP_VERSION,
  INSET_COUNTY,
  loadBasemap,
  mapPoints,
  pathData,
  placeLabels,
  project,
} from "../../site/app.js";

const FILE = new URL("../../site/basemap.json", import.meta.url);
const BASEMAP = JSON.parse(readFileSync(FILE, "utf-8"));

const MONITORS = [
  ["040130019", 33.48378, -112.14256],
  ["040131003", 33.41018, -111.86536],
  ["040131004", 33.56031, -112.06619],
  ["040132001", 33.57453, -112.19193],
  ["040134003", 33.40314, -112.07526],
  ["040134005", 33.41123, -111.93471],
  ["040139812", 33.4265, -112.11821],
  ["040139997", 33.503833, -112.095767],
  ["040210001", 32.877583, -111.752222],
  ["040213015", 32.884761, -112.03705],
];

const LATEST = {
  version: 3,
  forecasts: MONITORS.map(([site_id, lat, lon], i) => ({
    site_id,
    site_name: site_id,
    lat,
    lon,
    pm25_ug_m3: i + 1,
    aqi: i + 1,
    category: "Good",
    color: "#00e400",
    text_color: "#000000",
  })),
  no_forecast: [],
};

function inRing([x, y], ring) {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i];
    const [xj, yj] = ring[j];
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

test("the basemap file is small, of this page's version, and in Arizona", () => {
  assert.ok(statSync(FILE).size <= BASEMAP_MAX_BYTES, `${statSync(FILE).size} bytes`);
  assert.equal(BASEMAP.version, BASEMAP_VERSION);
  assert.deepEqual(
    BASEMAP.freeways.map((f) => f.name),
    ["I-10", "I-17", "Loop 101", "Loop 202"],
  );
  assert.deepEqual(
    BASEMAP.counties.map((c) => c.county),
    ["013", "021"],
  );
  assert.equal(BASEMAP.places.length, 6);
  const all = [
    ...BASEMAP.freeways.flatMap((f) => f.lines.flat()),
    ...BASEMAP.counties.flatMap((c) => c.rings.flat()),
    ...BASEMAP.places.map((p) => p.at),
  ];
  for (const [lon, lat] of all) {
    assert.ok(lon > -115 && lon < -109 && lat > 31 && lat < 37.1, `${lon}, ${lat}`);
  }
});

test("every monitor lies inside its own county, through the page's projection", () => {
  const { metro, inset } = mapPoints(LATEST);
  for (const [panel, width] of [
    [metro, 360],
    [inset, 320],
  ]) {
    const placed = project(panel, width, 19);
    for (const p of placed.points) {
      const own = p.siteId.slice(2, 5);
      for (const county of BASEMAP.counties) {
        const rings = county.rings.map((r) => r.map(([lon, lat]) => placed.toXY(lon, lat)));
        const inside = rings.some((r) => inRing([p.x, p.y], r));
        assert.equal(inside, county.county === own, `${p.siteId} in ${county.name}`);
      }
    }
  }
  assert.equal(INSET_COUNTY, "021");
});

test("toXY places any longitude and latitude exactly as the points are placed", () => {
  const { metro } = mapPoints(LATEST);
  const placed = project(metro, 400, 20);
  for (const p of placed.points) {
    const [x, y] = placed.toXY(p.lon, p.lat);
    assert.ok(Math.abs(x - p.x) < 0.01 && Math.abs(y - p.y) < 0.01, p.siteId);
  }
});

test("a line becomes one SVG path, each part a move then straight runs", () => {
  const toXY = (lon, lat) => [lon * 10, -lat * 10];
  assert.equal(
    pathData(
      [
        [
          [1, -1],
          [2, -3],
        ],
        [
          [5, 5],
          [6, 6],
          [7, 7.123],
        ],
      ],
      toXY,
    ),
    "M10 10L20 30M50 -50L60 -60L70 -71.23",
  );
  assert.equal(pathData([], toXY), "");
});

test("a label is kept at its point, or a line above or below, inside its box and clear", () => {
  const box = { width: 200, height: 100 };
  const marks = [{ x: 50, y: 50 }];
  const label = (name, x, y) => ({ name, x, y, width: 40, height: 12 });
  const kept = placeLabels(
    [
      label("clear", 150, 30),
      label("on a dot", 60, 50),
      label("near a dot", 50, 68),
      label("over the edge", 190, 30),
      label("over a kept label", 160, 35),
      label("below", 150, 80),
    ],
    marks,
    box,
    11 + 3,
  );
  assert.deepEqual(
    kept.map((l) => [l.name, l.y]),
    [
      ["clear", 30],
      ["near a dot", 80],
      ["over a kept label", 47],
      ["below", 80],
    ],
  );
});

test("the map's ground margin shows that many km beyond the outermost dots, to scale", () => {
  const { metro } = mapPoints(LATEST);
  const tight = project(metro, 400, 20);
  const wide = project(metro, 400, 20, 5);
  const xs = wide.points.map((p) => p.x);
  const ys = wide.points.map((p) => p.y);
  const near = (a, b) => Math.abs(a - b) < 0.02;
  assert.ok(near((Math.min(...xs) - 20) * wide.kmPerPx, 5), "west");
  assert.ok(near((400 - 20 - Math.max(...xs)) * wide.kmPerPx, 5), "east");
  assert.ok(near((Math.min(...ys) - 20) * wide.kmPerPx, 5), "north");
  assert.ok(near((wide.height - 20 - Math.max(...ys)) * wide.kmPerPx, 5), "south");
  assert.ok(wide.kmPerPx > tight.kmPerPx, "the margin costs scale");
});

test("a missing, broken or newer basemap draws the map without one", async () => {
  assert.equal(
    await loadBasemap(async () => {
      throw new Error("404");
    }),
    null,
  );
  assert.equal(await loadBasemap(async () => ({ version: BASEMAP_VERSION + 1 })), null);
  assert.equal(await loadBasemap(async () => ({ version: BASEMAP_VERSION })), null);
  const ok = await loadBasemap(async () => BASEMAP);
  assert.equal(ok, BASEMAP);
});

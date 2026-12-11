import assert from "node:assert/strict";
import { test } from "node:test";

import {
  INSET_COUNTY,
  mapPoints,
  mapRanks,
  project,
  SCALE_STEPS_KM,
  scaleBar,
  showsMap,
} from "../../site/app.js";

const KM_PER_DEG = 111.32;

function monitor(site_id, site_name, lat, lon, pm25_ug_m3) {
  return {
    site_id,
    site_name,
    lat,
    lon,
    pm25_ug_m3,
    aqi: Math.round(pm25_ug_m3 * 4),
    category: "Moderate",
    color: "#ffff00",
    text_color: "#000000",
  };
}

const LATEST = {
  version: 3,
  forecasts: [
    monitor("040130019", "West Phoenix", 33.48378, -112.14256, 9.5),
    monitor("040131003", "Mesa - Brooks Reservoir", 33.41018, -111.86536, 14.2),
    monitor("040134003", "South Phoenix", 33.40314, -112.07526, 14.2),
    monitor("040213015", "Hidden Valley", 32.884761, -112.03705, 3.1),
  ],
  no_forecast: [
    { site_id: "040210001", site_name: "Casa Grande Downtown", lat: 32.877583, lon: -111.752222 },
  ],
};

function km(a, b) {
  const midLat = ((a.lat + b.lat) / 2) * (Math.PI / 180);
  const dx = (b.lon - a.lon) * KM_PER_DEG * Math.cos(midLat);
  const dy = (b.lat - a.lat) * KM_PER_DEG;
  return Math.hypot(dx, dy);
}

test("the map is drawn only from latest.json version 3 on (D-097)", () => {
  assert.equal(showsMap({ version: 2 }), false);
  assert.equal(showsMap({ version: 3 }), true);
  assert.equal(showsMap({}), false);
});

test("ranks follow the table: highest PM2.5 first, ties by site ID, from 1", () => {
  const ranks = mapRanks(LATEST.forecasts);
  assert.deepEqual(
    [...ranks.entries()],
    [
      ["040131003", 1],
      ["040134003", 2],
      ["040130019", 3],
      ["040213015", 4],
    ],
  );
});

test("Pinal's monitors go to the inset, by the county in their site ID", () => {
  assert.equal(INSET_COUNTY, "021");
  const { metro, inset } = mapPoints(LATEST);
  assert.deepEqual(
    metro.map((p) => p.siteId),
    ["040130019", "040131003", "040134003"],
  );
  assert.deepEqual(
    inset.map((p) => p.siteId),
    ["040213015", "040210001"],
  );
});

test("a monitor without a forecast is on the map with no rank and no colour", () => {
  const ring = mapPoints(LATEST).inset.find((p) => p.siteId === "040210001");
  assert.deepEqual(ring, {
    siteId: "040210001",
    name: "Casa Grande Downtown",
    lat: 32.877583,
    lon: -111.752222,
    rank: null,
    pm25: null,
    aqi: null,
    category: null,
    color: null,
    textColor: null,
  });
  const dot = mapPoints(LATEST).metro.find((p) => p.siteId === "040131003");
  assert.equal(dot.rank, 1);
  assert.equal(dot.color, "#ffff00");
});

test("the projection keeps north up, east right, and one scale both ways", () => {
  const { metro } = mapPoints(LATEST);
  const { points, height, kmPerPx } = project(metro, 400, 20);
  const [west, mesa, south] = points;
  assert.ok(mesa.x > south.x && south.x > west.x, "east is to the right");
  assert.ok(west.y < south.y, "north is up");
  for (const [a, b] of [
    [west, mesa],
    [west, south],
    [mesa, south],
  ]) {
    const px = Math.hypot(b.x - a.x, b.y - a.y);
    assert.ok(Math.abs(px * kmPerPx - km(a, b)) / km(a, b) < 0.01, `${a.siteId}–${b.siteId}`);
  }
  for (const p of points) {
    assert.ok(p.x >= 20 && p.x <= 380 && p.y >= 20 && p.y <= height - 20, p.siteId);
  }
  assert.equal(Math.min(...points.map((p) => p.x)), 20, "the widest span fills the width");
  assert.equal(Math.max(...points.map((p) => p.x)), 380);
});

test("a panel whose points all sit on one line still gets a usable height", () => {
  const flat = [
    { siteId: "a", lat: 33, lon: -112.1 },
    { siteId: "b", lat: 33, lon: -111.9 },
  ];
  const { points, height } = project(flat, 300, 15);
  assert.equal(height, 30);
  assert.deepEqual(
    points.map((p) => p.y),
    [15, 15],
  );
});

test("the scale bar is a round length that fits its room, the longest that does", () => {
  assert.deepEqual(SCALE_STEPS_KM, [1, 2, 5, 10, 20, 50]);
  for (const kmPerPx of [0.02, 0.05, 0.09, 0.13, 0.4]) {
    const bar = scaleBar(kmPerPx, 100);
    assert.ok(SCALE_STEPS_KM.includes(bar.km), `${kmPerPx}`);
    assert.ok(bar.px <= 100, `${kmPerPx}`);
    assert.ok(Math.abs(bar.px * kmPerPx - bar.km) < 1e-9);
    const next = SCALE_STEPS_KM[SCALE_STEPS_KM.indexOf(bar.km) + 1];
    assert.ok(next === undefined || next / kmPerPx > 100, `${kmPerPx}: ${next} km would fit`);
  }
  assert.deepEqual(scaleBar(0.09, 100), { km: 5, px: 5 / 0.09 });
});

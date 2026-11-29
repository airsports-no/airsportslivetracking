#!/usr/bin/env node
// Plays a GPX track into the running emulator's GPS in real time: each point is sent with `adb emu geo fix` when the
// wall clock reaches the point's own time (the server scores positions against the flight's schedule, so the times must
// line up with the clock). Points already in the past are skipped, so it can start in the middle of a track.
//
//   node app/feed-gpx.mjs <file.gpx> [--until-seconds N] [--lead-seconds N]
//
// --until-seconds: stop after this many seconds of playing; --lead-seconds: do not start earlier than this many
// seconds before the first point still to come (default: wait for it).
import { readFileSync } from "node:fs";
import { execFile } from "node:child_process";

const args = process.argv.slice(2);
const file = args.find((a) => !a.startsWith("--"));
const option = (name, fallback) => {
  const i = args.indexOf(name);
  return i >= 0 ? Number(args[i + 1]) : fallback;
};
if (!file) {
  console.error("usage: feed-gpx.mjs <file.gpx> [--until-seconds N]");
  process.exit(2);
}
const until = option("--until-seconds", Infinity);
const points = [...readFileSync(file, "utf8").matchAll(/<trkpt lat="([^"]+)" lon="([^"]+)">\s*<ele>([^<]*)<\/ele>\s*<time>([^<]+)<\/time>/g)].map((m) => ({
  lat: Number(m[1]),
  lon: Number(m[2]),
  ele: Number(m[3]),
  at: Date.parse(m[4]),
}));
if (!points.length) {
  console.error("no points in " + file);
  process.exit(1);
}
const metres = (a, b) => {
  const R = 6371000, rad = Math.PI / 180;
  const dLat = (b.lat - a.lat) * rad, dLon = (b.lon - a.lon) * rad;
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(h));
};
const send = (p, speedMs) =>
  new Promise((resolve) => execFile("adb", ["emu", "geo", "fix", String(p.lon), String(p.lat), String(p.ele), "12", String(speedMs.toFixed(1))], () => resolve()));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const startedAt = Date.now();
let sent = 0;
for (let i = 0; i < points.length; i++) {
  const p = points[i];
  if (p.at < Date.now() - 1500) continue;
  if (Date.now() - startedAt > until * 1000) break;
  const wait = p.at - Date.now();
  if (wait > 0) await sleep(wait);
  const speed = i > 0 ? metres(points[i - 1], p) / Math.max(0.5, (p.at - points[i - 1].at) / 1000) : 0;
  await send(p, speed);
  sent++;
}
console.log(`sent ${sent} of ${points.length} points`);

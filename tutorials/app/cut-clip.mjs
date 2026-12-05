#!/usr/bin/env node
// Cuts a phone recording (record-app.mjs) down to the stretches that tell a story: hard cuts, 30 fps, no sound, optionally with a
// part of the picture covered (`mask` below a line, `bands` for strips) (a list that must not be on screen), and writes the pilot's taps (<clip>.taps.json) mapped to the
// cut's own time, for the `taps` option of an ad's video scene (a ring at each tap).
//
//   node app/cut-clip.mjs app/cuts/fly-today-register.json
//
// The spec: { source, taps, out, offset, segments: [{ from, to, label?, mask?: { y, color }, source?, taps?, offset? }] } (paths from tutorials/, seconds of the
// source). A segment may have a source, taps log and offset of its own (a cut of several recordings in one file); a log written by hand for a
// recording made before taps were logged is on the file's own clock, so its offset is 0. `offset` is added to the logged tap times: they are on the script's clock, the touch lands about 0.2 s after (adb's own
// delay and the recorder's start). Prints the taps as `{ t, x, y }` to paste into the ad, and where each lands.
import { spawnSync } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const specFile = process.argv[2];
if (!specFile) {
  console.error("usage: node app/cut-clip.mjs <spec.json>");
  process.exit(1);
}
const spec = JSON.parse(readFileSync(path.resolve(root, specFile), "utf8"));
const logs = new Map();
const logOf = (file) => {
  if (!logs.has(file)) logs.set(file, JSON.parse(readFileSync(path.resolve(root, file), "utf8")));
  return logs.get(file);
};
const defaultOffset = spec.offset ?? 0.2;
// One input for each segment (the same file twice when several segments are from it: a filter graph cannot use one input label twice)
const sources = spec.segments.map((segment) => segment.source ?? spec.source);

const chains = [];
let start = 0;
const out = { taps: [], segments: [] };
spec.segments.forEach((segment, index) => {
  // `mask` covers everything below y; `bands` ([{ y, h, color }], fractions of the height) cover a horizontal strip each (a line of text that
  // must not be on screen, such as the local site's "the e-mail could not be sent")
  const mask =
    (segment.mask ? `,drawbox=x=0:y=ih*${segment.mask.y}:w=iw:h=ih*${1 - segment.mask.y}:color=${segment.mask.color}:t=fill` : "") +
    (segment.bands ?? []).map((band) => `,drawbox=x=0:y=ih*${band.y}:w=iw:h=ih*${band.h}:color=${band.color}:t=fill`).join("");
  const input = index;
  chains.push(`[${input}:v]trim=start=${segment.from}:end=${segment.to},setpts=PTS-STARTPTS${mask},fps=30[v${index}]`);
  const length = segment.to - segment.from;
  const log = logOf(segment.taps ?? spec.taps);
  const offset = segment.offset ?? defaultOffset;
  for (const tap of log.taps) {
    const at = tap.t + offset;
    if (at >= segment.from && at <= segment.to) out.taps.push({ t: Number((start + at - segment.from).toFixed(2)), x: tap.x, y: tap.y, label: tap.label, before: Number((at - segment.from).toFixed(2)), after: Number((segment.to - at).toFixed(2)) });
  }
  out.segments.push({ label: segment.label, start: Number(start.toFixed(2)), length: Number(length.toFixed(2)) });
  start += length;
});
const filter = `${chains.join(";")};${spec.segments.map((_, i) => `[v${i}]`).join("")}concat=n=${spec.segments.length}:v=1:a=0[v]`;
const result = spawnSync("ffmpeg", ["-y", "-loglevel", "error", ...sources.flatMap((source) => ["-i", path.resolve(root, source)]), "-filter_complex", filter, "-map", "[v]", "-an", "-c:v", "libx264", "-preset", "slow", "-crf", "24", "-pix_fmt", "yuv420p", "-movflags", "+faststart", path.resolve(root, spec.out)], { encoding: "utf8" });
if (result.status !== 0) {
  console.error(result.stderr);
  process.exit(1);
}
writeFileSync(path.resolve(root, spec.out.replace(/\.mp4$/, ".taps.json")), JSON.stringify({ taps: out.taps.map(({ t, x, y }) => ({ t, x, y })) }, null, 2) + "\n");
console.log(`${spec.out}: ${start.toFixed(2)} s in ${spec.segments.length} cuts`);
for (const s of out.segments) console.log(`  ${s.start.toFixed(2)} +${s.length.toFixed(2)}  ${s.label ?? ""}`);
for (const t of out.taps) console.log(`  tap ${t.t}  (${t.x}, ${t.y})  ${t.label}  ${t.before} s before, ${t.after} s after`);

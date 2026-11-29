import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { brand } from "../remotion/brand";
import {
  AD_SHAPES,
  adCompositionId,
  adMediaFiles,
  adRecordings,
  MEDIA_DIR,
  clipRecording,
  resolveAd,
  shapeWarnings,
  type Ad,
  type AdShape,
  type MediaInfo,
  videoFor,
  type ResolvedAd,
} from "../shared/ad";
import type { Timeline } from "../shared/timeline";
import { OUT_DIR, RECORDINGS_DIR, ROOT } from "./config";

// npm run ad -- <name> [--shape vertical|square|wide|all] [--draft] [--check]
//
// Renders ads/<name>.ts (an advertisement: see shared/ad.ts and README.md) to out/ads/<name>-<shape>.mp4, by default
// in all three shapes. --draft: half resolution. --check: only validates the definition (the recordings exist, the
// stretches resolve, the length, text that is too long for its size) and renders nothing.

const args = process.argv.slice(2);
const shapeIndex = args.indexOf("--shape");
const shapeArgument = shapeIndex >= 0 ? args[shapeIndex + 1] : "all";
const positional = args.filter((argument, index) => !argument.startsWith("--") && args[index - 1] !== "--shape");
const known = ["--shape", "--draft", "--check"];
const unknown = args.filter((argument) => argument.startsWith("--") && !known.includes(argument));
const usage = "Usage: npm run ad -- <name> [--shape vertical|square|wide|all] [--draft] [--check]";
const name = positional[0] ? path.basename(positional[0]).replace(/\.ts$/, "") : undefined;
if (!name || positional.length > 1 || unknown.length > 0 || !(shapeArgument === "all" || AD_SHAPES.includes(shapeArgument as AdShape))) {
  console.error(unknown.length ? `Unknown option ${unknown.join(" ")}\n${usage}` : usage);
  process.exit(1);
}
const draft = args.includes("--draft");
const checkOnly = args.includes("--check");
const shapes = shapeArgument === "all" ? AD_SHAPES : [shapeArgument as AdShape];

const file = path.join(ROOT, "ads", `${name}.ts`);
if (!existsSync(file)) {
  console.error(`There is no advertisement ads/${name}.ts`);
  process.exit(1);
}
const ad: Ad = (await import(pathToFileURL(file).href)).default;
if (!ad || !Array.isArray(ad.scenes)) {
  console.error(`ads/${name}.ts has no default export from defineAd({ scenes: [...] })`);
  process.exit(1);
}

const timelines: Record<string, Timeline | undefined> = {};
for (const recording of adRecordings(ad)) {
  const timelineFile = path.join(RECORDINGS_DIR, recording, "timeline.json");
  timelines[recording] = existsSync(timelineFile) ? JSON.parse(readFileSync(timelineFile, "utf8")) : undefined;
}

// The video files of video scenes, probed with ffprobe (size, length, whether there is sound)
const media: Record<string, MediaInfo | undefined> = {};
for (const name of adMediaFiles(ad)) {
  const mediaFile = path.join(ROOT, "public", MEDIA_DIR, name);
  if (!existsSync(mediaFile)) continue;
  const probe = spawnSync("ffprobe", ["-v", "error", "-show_entries", "stream=codec_type,width,height:format=duration", "-of", "json", mediaFile], { encoding: "utf8" });
  try {
    const data = JSON.parse(probe.stdout) as { streams: { codec_type: string; width?: number; height?: number }[]; format: { duration: string } };
    const video = data.streams.find((stream) => stream.codec_type === "video");
    if (video?.width && video.height) {
      media[name] = { width: video.width, height: video.height, seconds: Number(data.format.duration), hasAudio: data.streams.some((stream) => stream.codec_type === "audio") };
    }
  } catch {
    // reported below as a file that cannot be read
  }
}

const seconds = (ms: number) => `${(ms / 1000).toFixed(1)} s`;
const resolvedBy = new Map<AdShape, ResolvedAd>(shapes.map((shape) => [shape, resolveAd(ad, timelines, shape, undefined, media)]));
const errors = new Set<string>();
const warnings = new Set<string>();
for (const [shape, resolved] of resolvedBy) {
  resolved.errors.forEach((error) => errors.add(error));
  resolved.warnings.forEach((warning) => warnings.add(warning));
  shapeWarnings(ad, shape, timelines, media).forEach((warning) => warnings.add(warning));
}
if (ad.music !== false) {
  const musicFile = path.join(ROOT, "public", ad.music ?? brand.music.file);
  if (!existsSync(musicFile)) errors.add(`The background music ${musicFile} is missing: npm run fetch-assets, or music: false`);
}

// The scenes as the first shape has them (clips can differ in length between shapes when they use other recordings)
const first = resolvedBy.get(shapes[0])!;
console.log(`Advertisement ${name}: ${first.scenes.length} scenes, ${seconds(first.totalMs)}`);
for (const item of first.scenes) {
  const { scene } = item;
  const detail =
    scene.kind === "text"
      ? scene.lines.map((line) => `"${line}"`).join(" / ")
      : scene.kind === "end"
        ? `"${scene.line}"`
        : scene.kind === "video"
          ? `${[...new Set(shapes.map((shape) => videoFor(scene, shape).file))].join(" / ")}` +
            `${scene.frame === "phone" ? ", in a phone" : ""}${scene.audio ? ", with its sound" : ""}${scene.text ? `, text "${typeof scene.text === "string" ? scene.text : scene.text.text}"` : ""}`
          : `${[...new Set(shapes.map((shape) => clipRecording(scene, shape)))].join(" / ")}` +
          (item.clip ? `, ${seconds(item.clip.endMs - item.clip.startMs)} of footage${item.clip.speed !== 1 ? ` at ${item.clip.speed}x` : ""}` : "") +
          (scene.text ? `, text "${typeof scene.text === "string" ? scene.text : scene.text.text}"` : "");
  console.log(`  ${String(item.index + 1).padStart(2)}  ${scene.kind.padEnd(5)} ${seconds(item.durationMs).padStart(7)}  ${item.index > 0 ? item.transition.padEnd(4) : "    "}  ${detail}`);
}
const lengths = shapes.map((shape) => `${shape} ${seconds(resolvedBy.get(shape)!.totalMs)}`);
if (new Set(shapes.map((shape) => Math.round(resolvedBy.get(shape)!.totalMs))).size > 1) console.log(`  lengths differ by shape: ${lengths.join(", ")}`);
for (const warning of warnings) console.warn(`  warning: ${warning}`);
for (const error of errors) console.error(`  error: ${error}`);
if (errors.size > 0) {
  console.error(`\nads/${name}.ts has ${errors.size} error(s)`);
  process.exit(1);
}
if (checkOnly) {
  console.log(`\nOK${warnings.size ? ` (${warnings.size} warning(s))` : ""}`);
  process.exit(0);
}

const outDir = path.join(OUT_DIR, "ads");
mkdirSync(outDir, { recursive: true });
const times: [string, number][] = [];
for (const shape of shapes) {
  const output = path.join(outDir, `${name}-${shape}.mp4`);
  console.log(`\n=== ${shape} ===`);
  const started = Date.now();
  const result = spawnSync(
    "npx",
    [
      "remotion",
      "render",
      adCompositionId(name, shape),
      output,
      "--image-format=jpeg",
      draft ? "--jpeg-quality=80" : "--jpeg-quality=95",
      draft ? "--crf=24" : "--crf=16",
      ...(draft ? ["--scale=0.5"] : []),
    ],
    { cwd: ROOT, stdio: "inherit" },
  );
  if (result.status !== 0) process.exit(result.status ?? 1);
  times.push([shape, (Date.now() - started) / 1000]);
  console.log(`Rendered ${path.relative(ROOT, output)} (${(statSync(output).size / 1e6).toFixed(1)} MB)`);
}
console.log("\nRender times:");
for (const [shape, time] of times) console.log(`  ${shape.padEnd(9)} ${time.toFixed(1)} s`);

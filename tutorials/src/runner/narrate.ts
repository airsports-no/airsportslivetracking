import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { findPauses } from "../shared/captions";
import { addedSays } from "../shared/edit";
import { parseMarks } from "../shared/marks";
import type { Say, Timeline } from "../shared/timeline";
import type { Timing, Voice } from "../shared/timing";
import { RECORDINGS_DIR, ROOT, SCRIPTS_DIR, settings, tutorialName } from "./config";
import { synthesise } from "./narration";
import { voiceWordTimes } from "./word-times";

// npm run narrate -- <tutorial>
//
// Makes the voice for every say() of the recording, with the timing file's text where it gives one, into
// public/recordings/<tutorial>/voice.json and narration/. Recording and rendering run this themselves: on its own it
// is for hearing a changed line in Studio. Only new or changed lines take time (the voice is cached).

export const timingFile = (name: string) => path.join(SCRIPTS_DIR, `${name}.timing.ts`);

export function loadTimeline(name: string): Timeline {
  const file = path.join(RECORDINGS_DIR, name, "timeline.json");
  if (!existsSync(file)) throw new Error(`${name} has not been recorded: npm run record -- ${name}`);
  const timeline: Timeline = JSON.parse(readFileSync(file, "utf8"));
  if (!timeline.steps) throw new Error(`${name} was recorded before narration was added afterwards: record it again`);
  // Sync title/subtitle/series/next from scripts/<name>.ts so changing them (especially after a -Live recording) needs no re-recording
  const scriptPath = path.join(SCRIPTS_DIR, `${name}.ts`);
  if (existsSync(scriptPath)) {
    const source = readFileSync(scriptPath, "utf8");
    const header = source.slice(0, source.indexOf("async run")).trim() || source;
    const stringField = (key: string) => {
      const match = header.match(new RegExp(`\\b${key}:\\s*("(?:\\\\.|[^"\\\\])*"|'(?:\\\\.|[^'\\\\])*')`));
      if (!match) return undefined;
      return match[1].startsWith('"') ? JSON.parse(match[1]) : match[1].slice(1, -1).replace(/\\'/g, "'");
    };
    const title = stringField("title");
    const subtitle = stringField("subtitle");
    const series = stringField("series");
    const next = stringField("next");
    if (title !== undefined) timeline.title = title;
    if (subtitle !== undefined) timeline.subtitle = subtitle;
    if (series !== undefined) timeline.series = series;
    if (next !== undefined) timeline.next = next;
  }
  return timeline;
}

export async function loadTiming(name: string): Promise<Timing> {
  const file = timingFile(name);
  if (!existsSync(file)) return {};
  // A new address each time, so a changed file is read again
  return (await import(`${pathToFileURL(file).href}?${Date.now()}`)).default ?? {};
}

export function loadVoice(name: string): Voice {
  const file = path.join(RECORDINGS_DIR, name, "voice.json");
  return existsSync(file) ? JSON.parse(readFileSync(file, "utf8")) : { lines: {} };
}

export async function narrate(name: string): Promise<Voice> {
  const timeline = loadTimeline(name);
  const timing = await loadTiming(name);
  const directory = path.join(RECORDINGS_DIR, name, "narration");
  mkdirSync(directory, { recursive: true });
  const voice: Voice = { lines: {} };
  // The recording's say() lines (with the timing file's text where it has one) and the lines it adds
  for (const say of [...timeline.says, ...addedSays(timeline, timing)]) {
    // The timing file's text can mark its own phrases with {braces}, as the script's can
    const override = timing.steps?.[say.step]?.text;
    const parsed = override !== undefined ? parseMarks(override) : { text: say.text, marks: (say as Say).marks ?? [] };
    const text = parsed.text;
    // The script's spoken form only belongs to the script's text
    const spoken = text === say.text ? say.spoken : undefined;
    const speech = await synthesise(text, spoken);
    const key = createHash("sha1")
      .update(JSON.stringify([settings.ttsProvider, settings.ttsVoice, settings.ttsSpeed, text, spoken]))
      .digest("hex")
      .slice(0, 16);
    const file = `${key}.wav`;
    writeFileSync(path.join(directory, file), speech.wav);
    const times = await voiceWordTimes(text, parsed.marks, speech.wav, spoken);
    voice.lines[say.step] = {
      text,
      file: `recordings/${name}/narration/${file}`,
      durationMs: speech.durationMs,
      pauses: findPauses(speech.wav),
      words: times.words,
      ...(parsed.marks.length ? { marks: times.marks } : {}),
    };
  }
  const used = new Set(Object.values(voice.lines).map((line) => path.basename(line.file)));
  for (const file of readdirSync(directory)) if (!used.has(file)) rmSync(path.join(directory, file));
  writeFileSync(path.join(RECORDINGS_DIR, name, "voice.json"), JSON.stringify(voice, null, 1));
  console.log(`Narration of ${name}: ${Object.keys(voice.lines).length} lines`);
  return voice;
}

// A timing file to start from, when the tutorial has none. Returns its path when it wrote one.
export function writeTimingTemplate(name: string): string | null {
  const file = timingFile(name);
  if (existsSync(file)) return null;
  writeFileSync(
    file,
    `import { defineTiming } from "../src/shared/timing";

// Timing changes for ${name}, applied when the video is made: no new recording is needed to try them, and a new
// recording gets them too. Steps are named "<chapter> #<n>" (the n-th step since that chapter() line): list them with
// npm run steps -- ${name}, or see the current one at the top left of the picture in Remotion Studio.
export default defineTiming({
  // How still stretches are cut: longer than minGapMs is shortened to keepGapMs
  // edit: { minGapMs: 700, keepGapMs: 250 },
  steps: {
    // Twice as fast from this step until the step "until" (by default the next one):
    // "Placing the points #3": { speed: 2, until: "Placing the points #12" },
    // The picture held 1.5 s longer before this step (negative: that much less of the wait before it):
    // "Placing the points #12": { holdMs: 1500 },
    // A say() step: start the line 0.5 s earlier, let the next step wait for it, and say something else:
    // "Placing the points #1": { delayMs: -500, wait: true, text: "..." },
    // Wait until the narration before this step has been said (showPdf does by default; false: it does not):
    // "Placing the points #5": { afterLine: true },
  },
  // On-screen text overlay cards added before a step (or add them live in npm run timing -- ${name}):
  // overlays: [
  //   { at: "Placing the points #1", title: "Tip", text: "Click on the map to add each waypoint", position: "top-right" },
  // ],
});
`,
  );
  return path.relative(ROOT, file);
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  const name = tutorialName(process.argv.slice(2).find((argument) => !argument.startsWith("--")));
  if (!name) {
    console.error("Usage: npm run narrate -- <tutorial name>");
    process.exit(1);
  }
  await narrate(name);
}

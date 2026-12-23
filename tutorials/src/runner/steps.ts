import { computeEdit } from "../shared/edit";
import { formatLint, lintEdit, videoClock } from "../shared/lint";
import { INTRO_MS, TRANSITION_MS } from "../shared/layout";
import { isHidden } from "../shared/timeline";
import { addedLineKeys, addedOverlayKeys } from "../shared/timing";
import { tutorialName } from "./config";
import { loadTiming, loadTimeline, loadVoice, timingFile } from "./narrate";

// npm run steps -- <tutorial>
//
// The steps of the recording by the names the timing file uses (scripts/<tutorial>.timing.ts), with where each is in
// the video as it is now and what the timing file changes about it

const lintOnly = process.argv.includes("--lint");
const name = tutorialName(process.argv.slice(2).find((argument) => !argument.startsWith("--")));
if (!name) {
  console.error("Usage: npm run steps -- <tutorial name> [--lint]");
  process.exit(1);
}
const timeline = loadTimeline(name);
const timing = await loadTiming(name);
const edit = computeEdit(timeline, loadVoice(name), timing);
const offset = INTRO_MS - TRANSITION_MS;
const clock = (ms: number) => {
  const tenths = Math.round(ms / 100);
  return `${Math.floor(tenths / 600)}:${String(Math.floor(tenths / 10) % 60).padStart(2, "0")}.${tenths % 10}`;
};
if (lintOnly) {
  const findings = lintEdit(timeline, edit);
  for (const warning of edit.warnings) console.warn(`  ${warning}`);
  if (findings.length === 0) console.log(`Lint: no line out of step with its picture (${edit.narration.length} lines)`);
  else {
    console.log(`Lint: ${findings.length} warning${findings.length === 1 ? "" : "s"} about narration and picture:`);
    for (const line of formatLint(name, findings)) console.log(line);
  }
  process.exit(0);
}
const width = Math.max(...timeline.steps.map((step) => step.id.length));
const lineKeys = addedLineKeys(timing.lines ?? []);
const overlayKeys = addedOverlayKeys(timing.overlays ?? []);
for (const step of timeline.steps) {
  // What the timing file adds before the step
  for (const chapter of (timing.chapters ?? []).filter((item) => item.at === step.id)) {
    console.log(`${"".padStart(7)}  ── chapter: ${chapter.title} (added)`);
  }
  (timing.overlays ?? []).forEach((item, index) => {
    if (item.at !== step.id) return;
    const placed = edit.overlays.find((other) => other.step === overlayKeys[index]);
    const where = placed ? clock(offset + placed.start) : "-";
    console.log(`${where.padStart(7)}  ${overlayKeys[index].padEnd(width)}  overlay(${JSON.stringify(item.text)}) (added)`);
  });
  (timing.lines ?? []).forEach((line, index) => {
    if (line.at !== step.id) return;
    const placed = edit.narration.find((item) => item.step === lineKeys[index]);
    const where = placed ? clock(offset + placed.start) : "-";
    console.log(`${where.padStart(7)}  ${lineKeys[index].padEnd(width)}  say(${JSON.stringify(line.text)}) (added)`);
  });
  const change = timing.steps?.[step.id];
  // A narration line: where it starts
  const line = edit.narration.find((item) => item.step === step.id);
  const where = isHidden(timeline, step.t) ? "hidden" : clock(offset + (line ? line.start : edit.toOut(step.t)));
  console.log(`${where.padStart(7)}  ${step.id.padEnd(width)}  ${step.label}${change ? `   <- ${JSON.stringify(change)}` : ""}`);
  // A tied line: where each of its actions is seen against where the sentence says it
  for (const action of line?.tie?.actions ?? []) {
    const how = action.anchor === "word" ? `at "${action.word}"` : action.anchor === "end" ? "as it ends" : action.anchor === "ms" ? `${action.offsetMs} ms in` : "shortly after it starts";
    const error = `${action.errorMs >= 0 ? "+" : "-"}${(Math.abs(action.errorMs) / 1000).toFixed(1)} s`;
    console.log(`${"".padStart(7)}  ${"".padEnd(width)}    tied: ${action.step} seen ${videoClock(action.seenOutMs)}, the sentence says it ${how} (${videoClock(action.targetOutMs)}): ${error}`);
  }
  if (line?.aside) console.log(`${"".padStart(7)}  ${"".padEnd(width)}    aside`);
}
console.log(`\nVideo ${clock(offset + edit.durationMs)} plus the end screen. Timing file: ${timingFile(name)}`);
for (const warning of edit.warnings) console.warn(warning);

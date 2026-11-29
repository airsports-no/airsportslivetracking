import { spawnSync } from "node:child_process";
import { existsSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import { OUT_DIR, RECORDINGS_DIR, ROOT, SCRIPTS_DIR, tutorialName } from "./config";
import { siteProblem } from "./site";

// npm run make -- <tutorial> [--final] [--from "<chapter>"] [--no-record]
//
// From script to video in one command: record (which first cleans up what earlier runs left, see cleanUp), the voice
// for new or changed lines, and the render. Draft (fast, half resolution) unless --final, which renders full quality
// with the stems for DaVinci Resolve. --from "<chapter>" is passed on to record; --no-record skips recording, for when
// only the narration or the timing file changed. Stops at the first stage that fails and says how to carry on.
//
// The stages are the commands of their own, run as they are: npm run record, npm run narrate, npm run render.

const args = process.argv.slice(2);
const final = args.includes("--final");
const noRecord = args.includes("--no-record");
const fromIndex = args.indexOf("--from");
const from = fromIndex >= 0 ? args[fromIndex + 1] : undefined;
const positional = args.filter((argument, index) => !argument.startsWith("--") && args[index - 1] !== "--from");
const unknown = args.filter((argument) => argument.startsWith("--") && !["--final", "--no-record", "--from"].includes(argument));
const name = tutorialName(positional[0]);
const usage = 'Usage: npm run make -- <tutorial> [--final] [--from "<chapter>"] [--no-record]';
if (!name || positional.length > 1 || unknown.length > 0 || (fromIndex >= 0 && (!from || from.startsWith("--")))) {
  console.error(unknown.length ? `Unknown option ${unknown.join(" ")}\n${usage}` : usage);
  process.exit(1);
}
if (noRecord && from) {
  console.error("--from records, --no-record does not: use one of them");
  process.exit(1);
}
if (!existsSync(path.join(SCRIPTS_DIR, `${name}.ts`))) {
  console.error(`There is no script scripts/${name}.ts`);
  process.exit(1);
}

const command = (extra = "") => `npm run make -- ${name}${final ? " --final" : ""}${extra}`;
const times: [string, number][] = [];

const stage = (title: string, script: string, scriptArgs: string[], resume: () => string, evidence?: () => string[]) => {
  console.log(`\n=== ${title} ===`);
  const started = Date.now();
  const result = spawnSync("npx", ["tsx", path.join("src", "runner", script), name, ...scriptArgs], { cwd: ROOT, stdio: "inherit" });
  const seconds = (Date.now() - started) / 1000;
  times.push([title, seconds]);
  if (result.status === 0) return;
  console.error(`\nmake stopped: the stage "${title}" failed after ${seconds.toFixed(0)} s (exit code ${result.status ?? result.signal}).`);
  for (const line of evidence?.() ?? []) console.error(`  ${line}`);
  console.error(`  After fixing it, carry on with:\n    ${resume()}`);
  summary();
  process.exit(result.status ?? 1);
};

const summary = () => {
  if (times.length === 0) return;
  console.log("\nStage times:");
  for (const [title, seconds] of times) console.log(`  ${title.padEnd(8)} ${seconds.toFixed(1)} s`);
  console.log(`  ${"total".padEnd(8)} ${times.reduce((sum, [, seconds]) => sum + seconds, 0).toFixed(1)} s`);
};

if (!noRecord) {
  const problem = await siteProblem();
  if (problem) {
    console.error(`make cannot start: ${problem}`);
    process.exit(1);
  }
}

const recordingStarted = Date.now();
if (!noRecord) {
  stage(
    "record",
    "record.ts",
    from ? ["--from", from] : [],
    () => {
      // What the stopped recording got to is kept: carry on from the chapter it stopped in
      try {
        const timeline = JSON.parse(readFileSync(path.join(RECORDINGS_DIR, name, "timeline.json"), "utf8"));
        const last = timeline.chapters?.at(-1)?.title;
        if (last) return command(` --from ${JSON.stringify(last)}`);
      } catch {}
      return command();
    },
    () => {
      const stopped = path.join(RECORDINGS_DIR, name, "stopped.png");
      const fresh = existsSync(stopped) && statSync(stopped).mtimeMs >= recordingStarted;
      return [
        "Look at the failure screenshot (the page as it was when the recording stopped; the error above names the script line):",
        fresh ? `  ${path.relative(process.cwd(), stopped)}` : "  (none was written)",
        "To see it as it happens, run: npm run record -- " + name + " --headed",
      ];
    },
  );
}
stage("voice", "narrate.ts", [], () => command(" --no-record"), () => ["The error above says why: the tutorial may not be recorded yet, or the voice is not set up (TTS_PROVIDER and its key in .env)"]);
stage("render", "render.ts", final ? [] : ["--draft"], () => command(" --no-record"));

summary();
const video = path.join(OUT_DIR, `${name}.mp4`);
console.log(`\nThe ${final ? "final" : "draft"} video: ${path.relative(process.cwd(), video)}`);
if (final) console.log(`With the stems and the DaVinci Resolve timeline beside it in ${path.relative(process.cwd(), OUT_DIR)}/ (${name}-picture.mp4, ${name}-voice.wav, ${name}-music.wav, ${name}-resolve.fcpxml).`);
console.log(`Next: adjust the pacing and the lines in the timing editor: npm run timing -- ${name}`);
console.log(`Then ${final ? "render again after changes" : "the full-quality video"}: npm run make -- ${name} --final --no-record`);
console.log(`To have the draft listened to (watches and listens, sends it to an outside service, takes a few minutes): npm run review -- ${name}`);

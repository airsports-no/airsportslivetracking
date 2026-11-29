import { spawn, spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { addedSays, computeEdit, stepSeenMoment } from "../shared/edit";
import { isHidden } from "../shared/timeline";
import { INTRO_MS, TRANSITION_MS } from "../shared/layout";
import {
  ANSWER_SCHEMA,
  clock,
  compareNarration,
  judgeMismatch,
  mergeAnswers,
  parseAnswer,
  planPieces,
  planPiecesAtSilences,
  type EditJudgement,
  quoted,
  reviewPrompt,
  words,
  type ExpectedLine,
  type LineResult,
  type LineStatus,
  type Piece,
  type PieceAnswer,
} from "../shared/review";
import { CACHE_DIR, OUT_DIR, RECORDINGS_DIR, ROOT, SCRIPTS_DIR } from "./config";
import { loadTiming, loadTimeline, loadVoice } from "./narrate";
import { applyPronunciations } from "./narration";

// npm run review -- <name> [--final] [--from <seconds>] [--to <seconds>] [--model <id>] [--parallel <n>] [--keep]
//
// Listens to a rendered draft (out/<name>.mp4, or an advertisement out/ads/<name>-<shape>.mp4, or any path to an mp4)
// with an outside reviewer that can both see and hear a video, and writes out/<name>-review.md and -review.json.
// What it checks: what the voice really says against what the script says, how it says it (words, codes and names
// pronounced wrongly, accent), whether the music drowns the voice, and where the words and the picture do not match.
//
// The video is cut into overlapping pieces (the reviewer reads a short excerpt at a time), each piece is sent to the
// reviewer on its own, and the answers are put together in code. The comparison with the script is made here, not by the
// reviewer. The reviewer's answers are data: they are never run, and they are quoted in the report.
//
// The reviewer is a command, TUTORIAL_REVIEW_COMMAND in .env. The default is Google's `agy` command line agent. Its
// words {model}, {schema} and {prompt} are replaced by the model, the JSON schema of the answer and the question; a
// command without {prompt} gets the question on its standard input. It must print the answer as JSON (agy's own
// --output-format json is understood, so is a plain JSON answer).

const args = process.argv.slice(2);
const usage =
  "Usage: npm run review -- <name or path to an mp4> [--final] [--from <seconds>] [--to <seconds>] [--model <id>] [--parallel <n>] [--keep]";
const valueOptions = ["--from", "--to", "--model", "--parallel"];
const flagOptions = ["--final", "--keep"];
const positional = args.filter((argument, index) => !argument.startsWith("--") && !valueOptions.includes(args[index - 1]));
const unknown = args.filter((argument) => argument.startsWith("--") && !valueOptions.includes(argument) && !flagOptions.includes(argument));
const option = (name: string) => {
  const index = args.indexOf(name);
  return index >= 0 ? args[index + 1] : undefined;
};
const fail = (message: string, code = 1): never => {
  console.error(message);
  process.exit(code);
};
if (positional.length !== 1 || unknown.length > 0) fail(unknown.length ? `Unknown option ${unknown.join(" ")}\n${usage}` : usage);
for (const name of valueOptions) {
  if (args.includes(name) && (!option(name) || option(name)!.startsWith("--"))) fail(`${name} needs a value\n${usage}`);
}
const final = args.includes("--final");
const keep = args.includes("--keep");
const fromArgument = option("--from") === undefined ? undefined : Number(option("--from"));
const toArgument = option("--to") === undefined ? undefined : Number(option("--to"));
if ((fromArgument !== undefined && !(fromArgument >= 0)) || (toArgument !== undefined && !(toArgument > 0))) fail(`--from and --to are seconds in the video\n${usage}`);
const parallel = Math.max(1, Math.floor(Number(option("--parallel") ?? 1)) || 1);

if (process.env.TUTORIAL_REVIEW === "0") {
  console.log("Reviewing is switched off (TUTORIAL_REVIEW=0 in .env). Remove it to listen to drafts.");
  process.exit(0);
}

const model = option("--model") || process.env.TUTORIAL_REVIEW_MODEL || "gemini-4-carbon-low";
const DEFAULT_COMMAND = "agy --sandbox --model {model} --print-timeout 330s --output-format json --json-schema {schema} -p {prompt}";
const commandTemplate = process.env.TUTORIAL_REVIEW_COMMAND || DEFAULT_COMMAND;
const PIECE_SECONDS = Number(process.env.TUTORIAL_REVIEW_PIECE_SECONDS || 50);
const OVERLAP_SECONDS = 6;
const PIECE_TIMEOUT_MS = Number(process.env.TUTORIAL_REVIEW_TIMEOUT_SECONDS || 150) * 1000;

// ---------------------------------------------------------------------------------------------------------------
// Which video

function findVideo(argument: string): string {
  const candidates = [argument, path.resolve(argument), path.join(OUT_DIR, argument), path.join(OUT_DIR, `${argument}.mp4`), path.join(OUT_DIR, "ads", argument), path.join(OUT_DIR, "ads", `${argument}.mp4`)];
  for (const candidate of candidates) {
    if (existsSync(candidate) && candidate.endsWith(".mp4")) return path.resolve(candidate);
  }
  return fail(`There is no video ${argument}: give a tutorial's name (out/<name>.mp4 from npm run make), an advertisement as <name>-<shape>, or a path to an mp4`);
}
const video = findVideo(positional[0]);
const base = path.basename(video, ".mp4");
const isAd = path.dirname(video) === path.join(OUT_DIR, "ads");

const probe = spawnSync("ffprobe", ["-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", video], { encoding: "utf8" });
if (probe.error || probe.status !== 0) fail("ffprobe (part of ffmpeg) is needed to read the video and was not found or failed");
const videoSeconds = Number(probe.stdout.trim());
const rangeFrom = Math.min(fromArgument ?? 0, videoSeconds);
const rangeTo = Math.min(toArgument ?? videoSeconds, videoSeconds);
if (!(rangeTo - rangeFrom > 1)) fail(`Nothing to review between ${rangeFrom} and ${rangeTo} seconds of a ${videoSeconds.toFixed(1)} second video`);

// ---------------------------------------------------------------------------------------------------------------
// What the narration is supposed to say

// actions: every moment something is seen in the video according to the edit (seconds), for judging the reviewer's reports
type Source = { lines: ExpectedLine[]; source: string; notes: string[]; actions: { seconds: number; label: string }[] };

const OFFSET_SECONDS = (INTRO_MS - TRANSITION_MS) / 1000;
const rel = (file: string) => path.relative(ROOT, file);

function readSrt(file: string): { start: number; end: number; text: string }[] {
  const seconds = (stamp: string) => {
    const match = stamp.match(/(\d+):(\d+):(\d+),(\d+)/);
    return match ? Number(match[1]) * 3600 + Number(match[2]) * 60 + Number(match[3]) + Number(match[4]) / 1000 : 0;
  };
  return readFileSync(file, "utf8")
    .split(/\r?\n\r?\n/)
    .flatMap((block) => {
      const rows = block.trim().split(/\r?\n/);
      const time = rows[1]?.match(/^(\S+) --> (\S+)/);
      return time ? [{ start: seconds(time[1]), end: seconds(time[2]), text: rows.slice(2).join(" ").trim() }] : [];
    });
}

async function expectedNarration(): Promise<Source> {
  if (isAd) {
    return { lines: [], source: "advertisements have no narration: any speech heard is reported as unexpected", notes: [], actions: [] };
  }
  const srtFile = path.join(OUT_DIR, `${base}.srt`);
  const srt = existsSync(srtFile) ? readSrt(srtFile) : [];
  const fromSubtitles = (note: string): Source => ({
    source: `${rel(srtFile)} (the subtitles of the render: one entry per caption part, so a long line is several entries)`,
    notes: [note],
    actions: [],
    lines: srt.map((cue, index) => ({
      step: `subtitle ${index + 1}`,
      start: cue.start,
      durationSeconds: cue.end - cue.start,
      text: cue.text,
      spoken: applyPronunciations(cue.text),
      where: `${rel(srtFile)} (cue ${index + 1}; the script line is not known)`,
    })),
  });

  const scriptFile = path.join(SCRIPTS_DIR, `${base}.ts`);
  if (!existsSync(scriptFile) || !existsSync(path.join(RECORDINGS_DIR, base, "timeline.json"))) {
    if (srt.length) return fromSubtitles(`There is no script and recording called ${base}: the subtitles are the only source.`);
    return { lines: [], source: "none: neither a recording nor subtitles were found", notes: ["There is nothing to compare the voice with, so only what the reviewer heard and saw is reported."], actions: [] };
  }
  const timeline = loadTimeline(base);
  const timing = await loadTiming(base);
  const edit = computeEdit(timeline, loadVoice(base), timing);
  const says = new Map([...timeline.says, ...addedSays(timeline, timing)].map((say) => [say.step, say]));
  const addedStep = new Set(addedSays(timeline, timing).map((say) => say.step));
  const lines: ExpectedLine[] = edit.narration.map((line) => {
    const say = says.get(line.step);
    const override = !addedStep.has(line.step) && timing.steps?.[line.step]?.text !== undefined;
    const spoken = !override && say?.spoken ? say.spoken : applyPronunciations(line.text);
    const scriptLine = timeline.steps.find((step) => step.id === line.step)?.line;
    const where = addedStep.has(line.step)
      ? `${rel(path.join(SCRIPTS_DIR, `${base}.timing.ts`))} (a line added before "${(say as { at?: string } | undefined)?.at ?? line.step}")`
      : override
        ? `${rel(path.join(SCRIPTS_DIR, `${base}.timing.ts`))} (the text of step "${line.step}"; the script's own say() is at ${scriptLine ? `${rel(scriptFile)}:${scriptLine}` : line.step})`
        : scriptLine
          ? `${rel(scriptFile)}:${scriptLine}`
          : `${rel(scriptFile)} (step "${line.step}")`;
    return {
      step: line.step,
      start: OFFSET_SECONDS + line.start / 1000,
      durationSeconds: line.durationMs / 1000,
      text: line.text,
      spoken,
      where,
      ...(line.aside ? { aside: true } : {}),
      ...(line.tie
        ? {
            tie: {
              nudgeMs: line.tie.nudgeMs,
              actions: line.tie.actions.map((action) => ({
                step: action.step,
                label: action.label,
                seenSeconds: OFFSET_SECONDS + action.seenOutMs / 1000,
                targetSeconds: OFFSET_SECONDS + action.targetOutMs / 1000,
                offsetSeconds: action.errorMs / 1000,
                anchor: action.anchor,
                ...(action.word ? { word: action.word } : {}),
              })),
            },
          }
        : {}),
    };
  });
  // Everything the edit shows happening: each step that is an action, where it is seen
  const sayIds = new Set(timeline.says.map((say) => say.step));
  const actions = timeline.steps.flatMap((step, index) =>
    sayIds.has(step.id) || step.label.startsWith("pause(") || isHidden(timeline, step.t)
      ? []
      : [{ seconds: OFFSET_SECONDS + edit.toOut(stepSeenMoment(timeline, index)) / 1000, label: `${step.id} (${step.label.slice(0, 50)})` }],
  );
  const notes: string[] = [];
  // The render's own subtitles must say the same, or the video was made from other narration than the recording now has
  if (srt.length) {
    const fromLines = words(lines.map((line) => line.text).join(" ")).join(" ");
    const fromCues = words(srt.map((cue) => cue.text).join(" ")).join(" ");
    if (fromLines !== fromCues) {
      return fromSubtitles(
        `The narration the recording and timing file give now differs from the subtitles of the video (${rel(srtFile)}): the video was probably rendered before a change. The subtitles are used instead; render again to compare with the script lines.`,
      );
    }
  } else {
    notes.push(`There is no ${base}.srt to check that the video was rendered from this narration.`);
  }
  return {
    lines,
    actions,
    source: `the recording's say() lines placed by the same edit the render uses (public/recordings/${base}/timeline.json and voice.json with scripts/${base}.timing.ts), spoken form from say(spoken) or pronunciations.json; verified word for word against ${base}.srt, which the render wrote`,
    notes,
  };
}

// ---------------------------------------------------------------------------------------------------------------
// The reviewer

function splitCommand(command: string): string[] {
  const parts: string[] = [];
  let current = "";
  let quote: string | null = null;
  let started = false;
  for (const character of command) {
    if (quote) {
      if (character === quote) quote = null;
      else current += character;
    } else if (character === '"' || character === "'") {
      quote = character;
      started = true;
    } else if (/\s/.test(character)) {
      if (started || current) parts.push(current);
      current = "";
      started = false;
    } else current += character;
  }
  if (started || current) parts.push(current);
  return parts;
}

const reviewerWords = splitCommand(commandTemplate);
const reviewerProgram = reviewerWords[0] ?? "";
const programCheck = spawnSync(reviewerProgram, ["--version"], { encoding: "utf8", timeout: 30000 });
if ((programCheck.error as NodeJS.ErrnoException | undefined)?.code === "ENOENT" || !reviewerProgram) {
  fail(
    `The reviewer command "${reviewerProgram}" is not installed. Install it and log in, or set TUTORIAL_REVIEW_COMMAND in .env to another reviewer (see .env.example). Reviewing is optional: npm run make does not need it, and TUTORIAL_REVIEW=0 in .env switches this command off.`,
  );
}

const schemaText = JSON.stringify(ANSWER_SCHEMA);
const LOGIN_PATTERN = /not logged in|log ?in required|please log ?in|login|sign in|unauthenticated|unauthori[sz]ed|credentials|authentication/i;

class ReviewerError extends Error {
  loginProblem: boolean;
  constructor(message: string, loginProblem = false) {
    super(message);
    this.loginProblem = loginProblem;
  }
}

function runReviewer(folder: string, prompt: string): Promise<unknown> {
  const replace = (word: string) => word.replaceAll("{model}", model).replaceAll("{schema}", schemaText).replaceAll("{prompt}", prompt);
  const commandArgs = reviewerWords.slice(1).map(replace);
  const promptOnStdin = !commandTemplate.includes("{prompt}");
  return new Promise((resolve, reject) => {
    // Only the folder with the clip is the reviewer's working folder; nothing is run through a shell
    const child = spawn(reviewerProgram, commandArgs, { cwd: folder, stdio: ["pipe", "pipe", "pipe"] });
    let stdout = "";
    let stderr = "";
    let timedOut = false;
    const timer = setTimeout(() => {
      timedOut = true;
      child.kill("SIGKILL");
    }, PIECE_TIMEOUT_MS);
    child.stdout.on("data", (chunk) => (stdout += chunk));
    child.stderr.on("data", (chunk) => (stderr += chunk));
    child.on("error", (error) => {
      clearTimeout(timer);
      reject(new ReviewerError(`could not run ${reviewerProgram}: ${error.message}`));
    });
    child.on("close", (code) => {
      clearTimeout(timer);
      const combined = `${stdout}\n${stderr}`;
      if (timedOut) return reject(new ReviewerError(`no answer within ${PIECE_TIMEOUT_MS / 1000} seconds`));
      let parsed: unknown;
      try {
        parsed = JSON.parse(stdout);
      } catch {
        parsed = undefined;
      }
      const envelope = parsed as Record<string, unknown> | undefined;
      if (envelope && typeof envelope === "object" && "status" in envelope && envelope.status !== "SUCCESS") {
        const message = String(envelope.error ?? envelope.status).slice(0, 300);
        return reject(new ReviewerError(message, LOGIN_PATTERN.test(message)));
      }
      if (code !== 0 && !envelope) {
        const message = combined.trim().split("\n").slice(-3).join(" ").slice(0, 300) || `exit code ${code}`;
        return reject(new ReviewerError(message, LOGIN_PATTERN.test(combined)));
      }
      if (envelope && typeof envelope === "object" && "structured_output" in envelope) return resolve(envelope.structured_output);
      if (envelope && typeof envelope === "object" && typeof envelope.response === "string") {
        const inner = envelope.response;
        try {
          return resolve(JSON.parse(inner.slice(inner.indexOf("{"), inner.lastIndexOf("}") + 1)));
        } catch {
          return reject(new ReviewerError("the answer was not JSON"));
        }
      }
      if (envelope && "speech_present" in envelope) return resolve(envelope);
      return reject(new ReviewerError("the answer was not the JSON that was asked for"));
    });
    if (promptOnStdin) child.stdin.write(prompt);
    child.stdin.end();
  });
}

// ---------------------------------------------------------------------------------------------------------------
// Pieces

type PieceRun = {
  piece: Piece;
  bytes: number;
  cached: boolean;
  seconds: number;
  attempts: number;
  error?: string;
  answer?: PieceAnswer;
  dropped: number;
};

const work = mkdtempSync(path.join(os.tmpdir(), "aslt-review-"));
const cacheDir = path.join(CACHE_DIR, "review");
mkdirSync(cacheDir, { recursive: true });

function cutPiece(piece: Piece): string {
  const folder = path.join(work, `piece-${String(piece.index + 1).padStart(2, "0")}`);
  mkdirSync(folder, { recursive: true });
  const clip = path.join(folder, "clip.mp4");
  // Small and slow-moving: the reviewer hears the sound at full quality and sees a few frames a second. 640 px wide, 10
  // frames a second reads as much as the full draft does for this purpose, and a piece of 90 seconds is about 1.5 MB.
  const width = final ? 960 : 640;
  const result = spawnSync(
    "ffmpeg",
    [
      "-y", "-loglevel", "error",
      "-ss", String(piece.start), "-t", String(piece.end - piece.start), "-i", video,
      "-vf", `scale=${width}:${width}:force_original_aspect_ratio=decrease:force_divisible_by=2,fps=${final ? 12 : 10}`,
      "-c:v", "libx264", "-crf", final ? "28" : "32", "-preset", "veryfast",
      "-c:a", "aac", "-b:a", final ? "96k" : "64k", "-ac", "1",
      "-movflags", "+faststart", clip,
    ],
    { encoding: "utf8" },
  );
  if (result.status !== 0) throw new Error(`ffmpeg could not cut seconds ${piece.start} to ${piece.end}: ${result.stderr?.slice(0, 300) || result.error?.message}`);
  return clip;
}

async function reviewPiece(piece: Piece): Promise<PieceRun> {
  const started = Date.now();
  const clip = cutPiece(piece);
  const folder = path.dirname(clip);
  const bytes = readFileSync(clip);
  const clipSeconds = piece.end - piece.start;
  const prompt = reviewPrompt(clipSeconds);
  const key = createHash("sha256").update(bytes).update("\0").update(prompt).update("\0").update(schemaText).update("\0").update(model).update("\0").update(commandTemplate).digest("hex");
  const cacheFile = path.join(cacheDir, `${key}.json`);
  const run: PieceRun = { piece, bytes: bytes.length, cached: false, seconds: 0, attempts: 0, dropped: 0 };
  if (existsSync(cacheFile)) {
    try {
      const cached = JSON.parse(readFileSync(cacheFile, "utf8"));
      const parsed = parseAnswer(cached.answer, clipSeconds);
      return { ...run, cached: true, answer: parsed.answer, dropped: parsed.dropped, seconds: 0 };
    } catch {}
  }
  let lastError = "";
  // Two more tries for an answer that did not come (the service sometimes stalls on a piece: a normal piece takes 20 s, a stalled one never answers), none for a login problem
  for (let attempt = 1; attempt <= 3; attempt++) {
    run.attempts = attempt;
    try {
      const raw = await runReviewer(folder, prompt);
      const parsed = parseAnswer(raw, clipSeconds);
      writeFileSync(cacheFile, JSON.stringify({ model, createdAt: new Date().toISOString(), answer: raw }));
      run.answer = parsed.answer;
      run.dropped = parsed.dropped;
      lastError = "";
      break;
    } catch (error) {
      lastError = error instanceof Error ? error.message : String(error);
      if (error instanceof ReviewerError && error.loginProblem) {
        lastError = `The reviewer is not logged in or not allowed (${lastError}). Log in with the reviewer's own command (for agy: run agy once), or set TUTORIAL_REVIEW_COMMAND in .env.`;
        break;
      }
    }
  }
  run.seconds = (Date.now() - started) / 1000;
  if (lastError) run.error = lastError;
  return run;
}

async function pool<T, R>(items: T[], size: number, task: (item: T) => Promise<R>): Promise<R[]> {
  const results: R[] = new Array(items.length);
  let next = 0;
  await Promise.all(
    Array.from({ length: Math.min(size, items.length) }, async () => {
      while (next < items.length) {
        const index = next++;
        results[index] = await task(items[index]);
      }
    }),
  );
  return results;
}

// ---------------------------------------------------------------------------------------------------------------
// Findings

type Finding = {
  time: number;
  type: "not_heard" | "heard_differently" | "timing" | "pronunciation" | "accent" | "music" | "mismatch" | "unscripted_speech" | "no_speech" | "unexpected_speech" | "piece_failed";
  severity: "high" | "medium" | "low";
  expected?: string;
  heard?: string;
  // The narration line at that time, for what the reviewer reported on its own (mismatches, music)
  context?: string;
  step?: string;
  where?: string;
  note: string;
  // not_heard / heard_differently: checked once more with a short clip centred on the line before being reported
  recheck?: "confirmed" | "not_possible";
  // Mismatches the reviewer reported, against what the edit itself measured
  judgement?: EditJudgement;
};

const TIMING_TOLERANCE_SECONDS = 3;

// What accent the configured voice should have, when that is knowable from its name (kokoro: af_/am_ American,
// bf_/bm_ British)
function expectedAccent(): string | undefined {
  const voice = process.env.TTS_VOICE || ((process.env.TTS_PROVIDER || "kokoro") === "kokoro" ? "af_heart" : "");
  if ((process.env.TTS_PROVIDER || "kokoro") !== "kokoro") return undefined;
  if (/^[ab][fm]_/.test(voice)) return voice.startsWith("a") ? "American" : "British";
  return undefined;
}

const nearestLine = (lines: ExpectedLine[], time: number) =>
  lines.find((line) => time >= line.start - 0.5 && time <= line.start + line.durationSeconds + 0.5) ??
  [...lines].filter((line) => line.start <= time + 0.5).at(-1);

// ---------------------------------------------------------------------------------------------------------------
// Main

const started = Date.now();
const expected = await expectedNarration();
const inRange = expected.lines.filter((line) => line.start >= rangeFrom - 0.5 && line.start + line.durationSeconds <= rangeTo + 0.5);
// With the tool's own narration the cuts are made in the silences between its lines, never inside a sentence; a video without
// (an advertisement, or one only the subtitles are known of) is cut into overlapping pieces
const lineEnds = [...expected.lines].sort((a, b) => a.start - b.start);
const silences = lineEnds.slice(0, -1).map((line, index) => ({ from: line.start + line.durationSeconds, to: lineEnds[index + 1].start })).filter((gap) => gap.to > gap.from);
const hasOwnLines = expected.lines.length > 0 && expected.actions.length > 0;
const pieces = hasOwnLines ? planPiecesAtSilences(rangeFrom, rangeTo, PIECE_SECONDS, silences) : planPieces(rangeFrom, rangeTo, PIECE_SECONDS, OVERLAP_SECONDS);
const cutInSpeech = pieces.filter((piece) => piece.cutInSpeech).length;
console.log(`Reviewing ${path.relative(process.cwd(), video)} (${clock(videoSeconds)}) in ${pieces.length} piece${pieces.length === 1 ? "" : "s"} of up to ${PIECE_SECONDS} s${hasOwnLines ? `, cut in the silences between narration lines${cutInSpeech ? ` (${cutInSpeech} piece${cutInSpeech === 1 ? "" : "s"} touch a cut that had to be made in speech)` : ""}` : ""}, model ${model}${parallel > 1 ? `, ${parallel} at a time` : ""}`);

let runs: PieceRun[] = [];
let loginProblem = false;
try {
  runs = await pool(pieces, parallel, async (piece) => {
    const label = `piece ${piece.index + 1}/${pieces.length} (${clock(piece.start)} to ${clock(piece.end)})`;
    const result = await reviewPiece(piece);
    console.log(`  ${label}: ${result.error ? `FAILED: ${result.error}` : result.cached ? "cached" : `${result.seconds.toFixed(0)} s`}`);
    if (result.error?.startsWith("The reviewer is not logged in")) loginProblem = true;
    return result;
  });
} finally {
  if (keep) console.log(`The pieces are kept in ${work}`);
  else rmSync(work, { recursive: true, force: true });
}

const good = runs.filter((run) => run.answer);
const failed = runs.filter((run) => !run.answer);
const merged = mergeAnswers(good.map((run) => ({ piece: run.piece, answer: run.answer! })));

// Lines in the stretch of a piece that failed cannot be judged
const unreadable = (time: number) => failed.some((run) => time >= run.piece.from && time < run.piece.to);
const checkedLines: ExpectedLine[] = inRange.map((line) => ({ ...line, unchecked: unreadable(line.start) || unreadable(line.start + line.durationSeconds) }));
const pronounce = (value: string) => applyPronunciations(value);
const transcriptSentences = merged.transcript.filter((sentence) => !unreadable(sentence.time));
const comparison = compareNarration(checkedLines, transcriptSentences, pronounce);

// A line reported as not heard, or heard differently, is checked once more with a short clip centred on it (a second or three of
// the lines around it), and reported only if it repeats: the first answer can come from a cut, or from the reviewer mishearing
const RECHECK_MARGIN_SECONDS = 2.5;
type Recheck = { line: LineResult; result: "confirmed" | "not_confirmed" | "failed"; heard?: string; differences?: LineResult["differences"]; status?: LineResult["status"]; share?: number };
const suspects = comparison.lines.filter((line) => line.status === "not_heard" || line.status === "heard_differently");
let recheckIndex = 0;
const rechecks: Recheck[] = suspects.length
  ? await pool(suspects, parallel, async (line): Promise<Recheck> => {
      const piece: Piece = {
        index: 100 + recheckIndex++,
        start: Math.max(0, line.start - RECHECK_MARGIN_SECONDS),
        end: Math.min(videoSeconds, line.start + line.durationSeconds + RECHECK_MARGIN_SECONDS),
        from: Math.max(0, line.start - RECHECK_MARGIN_SECONDS),
        to: Math.min(videoSeconds, line.start + line.durationSeconds + RECHECK_MARGIN_SECONDS),
      };
      const run = await reviewPiece(piece);
      if (!run.answer) return { line, result: "failed" };
      const again = mergeAnswers([{ piece, answer: run.answer }]);
      const second = compareNarration([{ ...line }], again.transcript, pronounce).lines[0];
      const confirmed = second.status === "not_heard" || second.status === "heard_differently";
      console.log(`  re-check of ${clock(line.start)} (${line.step}): ${confirmed ? "confirmed" : "not confirmed"}`);
      return { line, result: confirmed ? "confirmed" : "not_confirmed", heard: second.heard, differences: second.differences, status: second.status, share: second.matchedShare };
    })
  : [];
if (!keep) rmSync(work, { recursive: true, force: true });
const recheckOf = new Map(rechecks.map((item) => [item.line.step, item]));
const unconfirmed = rechecks.filter((item) => item.result === "not_confirmed");
// The table of every line shows the result after the re-check
const finalStatus = (line: LineResult): LineStatus => (recheckOf.get(line.step)?.result === "not_confirmed" ? "as_written" : recheckOf.get(line.step)?.status ?? line.status);

const findings: Finding[] = [];
for (const line of comparison.lines) {
  const common = { time: line.start, step: line.step, where: line.where };
  const check = recheckOf.get(line.step);
  if (check?.result === "not_confirmed") continue;
  const recheck = check ? (check.result === "confirmed" ? ("confirmed" as const) : ("not_possible" as const)) : undefined;
  const confirmedNote = recheck === "confirmed" ? " Confirmed on re-check (a clip centred on the line)." : recheck === "not_possible" ? " The re-check could not be made." : "";
  const status = check?.result === "confirmed" ? check.status! : line.status;
  const heard = check?.result === "confirmed" ? check.heard! : line.heard;
  const differences = check?.result === "confirmed" ? check.differences! : line.differences;
  const share = check?.result === "confirmed" ? check.share! : line.matchedShare;
  if (status === "not_heard") {
    findings.push({ ...common, type: "not_heard", severity: "high", expected: line.text, heard: heard || undefined, recheck, note: `The line was not heard (or too little of it).${confirmedNote}` });
  } else if (status === "heard_differently") {
    findings.push({
      ...common,
      type: "heard_differently",
      severity: share < 0.7 ? "high" : "medium",
      expected: line.text,
      heard,
      recheck,
      note: `Heard differently: ${differences.map((item) => `${quoted(item.expected || "(nothing)")} became ${quoted(item.heard || "(nothing)")}`).join("; ")}.${confirmedNote}`,
    });
  }
  if (line.offsetSeconds !== undefined && Math.abs(line.offsetSeconds) > TIMING_TOLERANCE_SECONDS) {
    findings.push({
      ...common,
      type: "timing",
      severity: "low",
      expected: line.text,
      note: `Heard about ${Math.abs(line.offsetSeconds).toFixed(0)} s ${line.offsetSeconds > 0 ? "later" : "earlier"} than the video starts the line (the reviewer's times are rough, so only large differences are reported).`,
    });
  }
}
for (const item of merged.mispronounced) {
  const line = nearestLine(expected.lines, item.time);
  findings.push({
    time: item.time,
    type: "pronunciation",
    severity: "medium",
    expected: item.word,
    heard: item.sounded,
    step: line?.step,
    where: line?.where,
    note: `The reviewer says ${quoted(item.word, 80)} sounded like ${quoted(item.sounded, 200)}.`,
  });
}
for (const item of merged.mismatches) {
  const line = nearestLine(expected.lines, item.time);
  // What the edit itself knows: the reviewer is only listened to for what the code cannot know
  const judgement = hasOwnLines ? judgeMismatch(item, line, expected.actions) : undefined;
  findings.push({
    time: item.time,
    type: "mismatch",
    severity: judgement?.verdict === "not_supported" ? "low" : "low",
    step: line?.step,
    where: line?.where,
    context: line?.text,
    judgement,
    note: `${item.kind.replace("_", " ")}: ${quoted(item.note)}`,
  });
}
for (const item of merged.musicNotes) {
  const line = nearestLine(expected.lines, item.time);
  findings.push({ time: item.time, type: "music", severity: "medium", step: line?.step, where: line?.where, note: `Music and voice: ${quoted(item.note)}` });
}
if (merged.musicMasksVoice && merged.musicNotes.length === 0) {
  findings.push({ time: rangeFrom, type: "music", severity: "medium", note: "The reviewer says the music makes the voice hard to follow somewhere, without saying where." });
}
for (const extra of comparison.extras) {
  const line = nearestLine(expected.lines, extra.time);
  findings.push({
    time: extra.time,
    type: expected.lines.length === 0 ? "unexpected_speech" : "unscripted_speech",
    severity: "medium",
    heard: extra.text,
    step: line?.step,
    where: line?.where,
    note: expected.lines.length === 0 ? "Speech was heard where the script has no narration." : "Words were heard that no narration line accounts for (the reviewer may have invented them).",
  });
}
if (merged.transcript.length === 0 && inRange.length > 0 && failed.length === 0) {
  findings.push({ time: rangeFrom, type: "no_speech", severity: "high", note: `No speech was heard at all, although the script has ${inRange.length} narration lines.` });
}
const accent = expectedAccent();
const distinctAccents = [...new Set(merged.accents.map((value) => value.toLowerCase()))];
if (accent && distinctAccents.length > 0 && !distinctAccents.some((value) => value.includes(accent.toLowerCase()))) {
  findings.push({ time: rangeFrom, type: "accent", severity: "medium", expected: accent, heard: distinctAccents.join(", "), note: `The configured voice should sound ${accent}; the reviewer heard ${distinctAccents.map((value) => quoted(value, 80)).join(", ")}.` });
}
for (const run of failed) {
  findings.push({ time: run.piece.from, type: "piece_failed", severity: "high", note: `Piece ${run.piece.index + 1} (${clock(run.piece.start)} to ${clock(run.piece.end)}) could not be reviewed: ${quoted(run.error ?? "", 300)}` });
}
findings.sort((a, b) => a.time - b.time);

// ---------------------------------------------------------------------------------------------------------------
// The report

const count = (status: LineResult["status"]) => comparison.lines.filter((line) => finalStatus(line) === status).length;
const byType = (type: Finding["type"]) => findings.filter((finding) => finding.type === type).length;
const wallSeconds = (Date.now() - started) / 1000;
const accentText = distinctAccents.length ? distinctAccents.join("; ") : merged.speechPresent ? "not stated" : "no speech";
const summary = {
  video: path.relative(ROOT, video),
  kind: isAd ? "advertisement" : "tutorial",
  durationSeconds: Number(videoSeconds.toFixed(1)),
  reviewedFrom: rangeFrom,
  reviewedTo: rangeTo,
  model,
  quality: final ? "final (960 px)" : "draft (640 px)",
  pieces: runs.length,
  piecesFailed: failed.length,
  piecesCached: runs.filter((run) => run.cached).length,
  seconds: Number(wallSeconds.toFixed(1)),
  narrationLines: comparison.lines.length,
  heardAsWritten: count("as_written"),
  heardDifferently: count("heard_differently"),
  notHeard: count("not_heard"),
  unchecked: count("unchecked"),
  rechecked: rechecks.length,
  recheckConfirmed: rechecks.filter((item) => item.result === "confirmed").length,
  recheckNotConfirmed: unconfirmed.length,
  recheckFailed: rechecks.filter((item) => item.result === "failed").length,
  unscriptedSpeech: comparison.extras.length,
  pronunciationReports: byType("pronunciation"),
  timingReports: byType("timing"),
  mismatchReports: byType("mismatch"),
  musicReports: byType("music"),
  accent: accentText,
  musicMasksVoice: merged.musicMasksVoice,
  findings: findings.length,
};

const tiedLines = expected.lines.filter((line) => line.tie);
const tiedActions = tiedLines.flatMap((line) => line.tie!.actions);
const tiedSummary = `Tied lines (from the edit's own numbers): ${tiedLines.length} lines, ${tiedActions.length} actions, ${tiedActions.filter((action) => Math.abs(action.offsetSeconds) <= 0.5).length} within 0.5 s of their words, largest offset ${tiedActions.length ? Math.max(...tiedActions.map((action) => Math.abs(action.offsetSeconds))).toFixed(1) : "0.0"} s`;
const summaryLines = [
  `${summary.video}: ${clock(videoSeconds)}, ${summary.pieces} piece${summary.pieces === 1 ? "" : "s"} (${summary.piecesCached} cached, ${summary.piecesFailed} failed), reviewed in ${wallSeconds.toFixed(0)} s by ${model}`,
  isAd
    ? `Speech: ${merged.speechPresent ? `heard ${merged.transcript.length} sentences in a video that has no narration` : "none, as expected"}`
    : `Narration lines ${summary.narrationLines}: ${summary.heardAsWritten} heard as written, ${summary.heardDifferently} heard differently, ${summary.notHeard} not heard${summary.unchecked ? `, ${summary.unchecked} unchecked` : ""}; ${summary.unscriptedSpeech} stretches of speech nobody scripted`,
  ...(rechecks.length ? [`Re-checked with a short clip centred on the line: ${summary.recheckConfirmed} of ${rechecks.length} confirmed, ${summary.recheckNotConfirmed} not confirmed (dropped: the cut or the reviewer's hearing)${summary.recheckFailed ? `, ${summary.recheckFailed} could not be re-checked` : ""}`] : []),
  ...(hasOwnLines ? [tiedSummary] : []),
  `Voice accent: ${accentText}${accent ? ` (the configured voice should be ${accent})` : ""}`,
  `Music over the voice: ${merged.musicMasksVoice ? "the reviewer says it makes the voice hard to follow" : "no problem reported"}`,
  `Reported by the reviewer: ${summary.pronunciationReports} pronunciations, ${summary.mismatchReports} words/picture mismatches, ${summary.timingReports} timing differences (computed here)`,
  `${findings.length} findings in all.`,
];

const sourceLine = expected.source;
const markdown: string[] = [];
markdown.push(`# Listening review: ${base}`, "");
markdown.push("```", ...summaryLines, "```", "");
markdown.push(
  `- Video: \`${summary.video}\`, ${clock(videoSeconds)}${rangeFrom > 0 || rangeTo < videoSeconds ? `, reviewed ${clock(rangeFrom)} to ${clock(rangeTo)}` : ""}`,
  `- Reviewer: \`${reviewerProgram}\`, model \`${model}\`, ${summary.quality}; ${hasOwnLines ? `pieces of up to ${PIECE_SECONDS} s cut in the silences between narration lines` : `pieces of up to ${PIECE_SECONDS} s overlapping ${OVERLAP_SECONDS} s`}`,
  `- Expected narration from: ${sourceLine}`,
);
for (const note of expected.notes) markdown.push(`- Note: ${note}`);
markdown.push("");
markdown.push("## How to read this", "");
markdown.push(
  "The video was sent to an outside AI service that can see and hear it. Everything it said is quoted below as data. Lines marked *heard differently* or *not heard* are computed here by comparing its transcript with the script, not judged by it, but its transcript can be wrong too: listen to the stretch before changing a script. Its times are rough (about 1 to 2 seconds). It misreads small on-screen text (ignored here) and sometimes reports a mismatch between words and picture that is not one. Pronunciation reports and mismatch reports are its opinion only; a mismatch is marked as agreeing with the edit's own numbers or not supported by them, because the edit placed every tied line itself and knows how far each action is from its words. A not heard or heard differently line was checked once more with a short clip centred on it and is reported only if it repeated.",
  "",
);
if (findings.length === 0) markdown.push("## Findings", "", "None.", "");
else {
  markdown.push(`## Findings in time order (${findings.length})`, "");
  findings.forEach((finding, index) => {
    markdown.push(`${index + 1}. **${clock(finding.time)}** ${finding.type.replace(/_/g, " ")} (${finding.severity})`);
    if (finding.expected) markdown.push(`   - Expected: ${quoted(finding.expected, 500)}`);
    if (finding.context) markdown.push(`   - Narration at that time: ${quoted(finding.context, 500)}`);
    if (finding.heard) markdown.push(`   - Heard: ${quoted(finding.heard, 500)}`);
    markdown.push(`   - ${finding.note}`);
    if (finding.judgement) {
      const label = { agrees: "agrees with the edit's own numbers", not_supported: "not supported by the edit", not_checkable: "not checkable from the edit" }[finding.judgement.verdict];
      markdown.push(`   - **${label}**: ${finding.judgement.note}`);
    }
    if (finding.where) markdown.push(`   - Fix in: \`${finding.where}\`${finding.step ? ` (step \`${finding.step}\`)` : ""}`);
  });
  markdown.push("");
}
if (tiedLines.length) {
  markdown.push(
    "## Tied lines, measured by the edit",
    "",
    "Where the edit placed each action against the words that name it. These are numbers from the recording and the voice, not the reviewer's opinion: the reviewer is listened to for pronunciation, accent, music and a picture that contradicts the words.",
    "",
    "| Line starts | Step | Action | Anchor | Seen | Words say | Offset |",
    "| --- | --- | --- | --- | --- | --- | --- |",
  );
  for (const line of tiedLines) {
    for (const action of line.tie!.actions) {
      markdown.push(`| ${clock(line.start)} | ${line.step} | ${quoted(action.label, 50).replace(/\|/g, " ")} | ${action.anchor === "word" ? quoted(action.word ?? "", 40) : action.anchor} | ${clock(action.seenSeconds)} | ${clock(action.targetSeconds)} | ${action.offsetSeconds >= 0 ? "+" : ""}${action.offsetSeconds.toFixed(1)} s |`);
    }
  }
  markdown.push("");
}
if (!isAd && comparison.lines.length) {
  markdown.push("## Every narration line", "", "| Video time | Result | Offset | Step | Line |", "| --- | --- | --- | --- | --- |");
  for (const line of comparison.lines) {
    const offset = line.offsetSeconds === undefined ? "" : `${line.offsetSeconds >= 0 ? "+" : ""}${line.offsetSeconds.toFixed(1)} s`;
    const check = recheckOf.get(line.step);
    const result = `${finalStatus(line).replace(/_/g, " ")}${check?.result === "not_confirmed" ? " (first pass: " + line.status.replace(/_/g, " ") + ", not confirmed on re-check)" : check?.result === "confirmed" ? " (confirmed on re-check)" : ""}`;
    markdown.push(`| ${clock(line.start)} | ${result} | ${offset} | ${line.step} | ${quoted(line.text, 90).replace(/\|/g, " ")} |`);
  }
  markdown.push("");
}
markdown.push("## What the reviewer heard", "");
if (merged.transcript.length === 0) markdown.push("Nothing: no speech.", "");
else {
  for (const sentence of merged.transcript) markdown.push(`- ${clock(sentence.time)} ${quoted(sentence.text, 500)}`);
  markdown.push("");
}
markdown.push("## Pieces", "", "| Piece | From | To | Size | Took | Result |", "| --- | --- | --- | --- | --- | --- |");
for (const run of runs) {
  markdown.push(`| ${run.piece.index + 1} | ${clock(run.piece.start)} | ${clock(run.piece.end)} | ${(run.bytes / 1e6).toFixed(1)} MB | ${run.cached ? "cached" : `${run.seconds.toFixed(0)} s`} | ${run.error ? `failed: ${quoted(run.error, 200).replace(/\|/g, " ")}` : "ok"}${run.dropped ? `, ${run.dropped} answers with impossible times dropped` : ""} |`);
}
markdown.push("");
writeFileSync(path.join(OUT_DIR, `${base}-review.md`), markdown.join("\n"));
writeFileSync(
  path.join(OUT_DIR, `${base}-review.json`),
  JSON.stringify(
    {
      summary,
      expectedSource: sourceLine,
      notes: expected.notes,
      findings,
      tiedLines: tiedLines.map((line) => ({ step: line.step, start: line.start, text: line.text, tie: line.tie })),
      rechecks: rechecks.map((item) => ({ step: item.line.step, start: item.line.start, firstPass: item.line.status, result: item.result })),
      lines: comparison.lines.map((line) => ({ ...line, finalStatus: finalStatus(line) })),
      unscriptedSpeech: comparison.extras,
      heard: merged.transcript,
      accents: merged.accents,
      pieces: runs.map((run) => ({ index: run.piece.index + 1, start: run.piece.start, end: run.piece.end, owns: [run.piece.from, run.piece.to], bytes: run.bytes, cached: run.cached, seconds: Number(run.seconds.toFixed(1)), attempts: run.attempts, error: run.error, dropped: run.dropped })),
    },
    null,
    1,
  ),
);

console.log("");
for (const line of summaryLines) console.log(line);
console.log(`Report: ${path.relative(process.cwd(), path.join(OUT_DIR, `${base}-review.md`))} and ${base}-review.json`);
if (loginProblem) console.error("The reviewer is not logged in or not allowed: log in with its own command, or set TUTORIAL_REVIEW_COMMAND in .env.");
if (failed.length > 0) {
  console.error(`${failed.length} of ${runs.length} pieces could not be reviewed: ${failed.map((run) => `${run.piece.index + 1} (${clock(run.piece.start)}-${clock(run.piece.end)}: ${run.error})`).join("; ")}. The other pieces' results are in the report.`);
  process.exit(2);
}

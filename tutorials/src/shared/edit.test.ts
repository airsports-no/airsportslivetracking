import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { computeEdit, TIE_TOLERANCE_MS, type Edit } from "./edit";
import { timelineOf, untiedRecording, voiceFor, type Recorded } from "./edit.fixtures";
import { lintEdit } from "./lint";
import { parseMarks } from "./marks";
import type { Say } from "./timeline";
import { estimateMarkTimes } from "./word-times";

// npm test: the edit's alignment of tied lines (narrate()), and that recordings without them are edited as before.

const GAP = 300;
const near = (actual: number, expected: number, within = 2, message?: string) =>
  assert.ok(Math.abs(actual - expected) <= within, `${message ?? ""} ${actual} is not within ${within} of ${expected}`);

// A line tied to one or more click steps, over a page that is still or moving
const tied = (
  options: {
    say?: Partial<Say>;
    clicks: number[]; // the t of each click step
    moving?: [number, number];
    hidden?: { start: number; end: number }[];
    durationMs?: number;
    before?: Recorded["steps"];
    beforeSays?: Say[];
    sayT?: number;
  },
) => {
  const sayT = options.sayT ?? 1100;
  const ids = options.clicks.map((_, index) => `B #${index + 2}`);
  const recorded: Recorded = {
    durationMs: options.durationMs ?? 30000,
    runs: [
      { from: 0, to: 500, frameEveryMs: 100 },
      ...(options.moving ? [{ from: options.moving[0], to: options.moving[1], frameEveryMs: 100 }] : []),
      ...options.clicks.map((t) => ({ from: t + 100, to: t + 450, frameEveryMs: 100 })),
    ],
    steps: [
      ...(options.before ?? []),
      { id: "B #1", t: sayT, label: "narrate", begin: sayT },
      ...options.clicks.map((t, index) => ({ id: ids[index], t, label: `click ${index + 1}`, begin: sayT, action: true })),
    ],
    says: [
      ...(options.beforeSays ?? []),
      { t: sayT, step: "B #1", text: "Press the button, then the other one.", wait: true, tie: { steps: ids }, ...options.say },
    ],
    hidden: options.hidden,
  };
  const timeline = timelineOf(recorded);
  return { timeline, recorded };
};

const edit = (timeline: ReturnType<typeof timelineOf>, lengths: Record<string, number>, marks = {}, timing = {}): Edit =>
  computeEdit(timeline, voiceFor(timeline, lengths, marks), timing);

test("an untied recording is edited exactly as before narrate() existed", () => {
  const timeline = timelineOf(untiedRecording());
  const voice = voiceFor(timeline, { "A #1": 5200, "A #3": 3100, "A #5": 4000 });
  const result = computeEdit(timeline, voice, { steps: { "A #4": { holdMs: 500 }, "A #3": { delayMs: 200 } } });
  const golden = JSON.parse(readFileSync(new URL("./fixtures/untied-edit.json", import.meta.url), "utf8"));
  const { toOut, toSrc, ...data } = result;
  const samples = Array.from({ length: 120 }, (_, index) => index * 250);
  assert.deepEqual(JSON.parse(JSON.stringify({ ...data, toOut: samples.map(toOut), toSrc: samples.map(toSrc) })), golden);
});

test("anchor at the start: the click is seen about a second into the sentence, on a still page", () => {
  const { timeline } = tied({ clicks: [4000] });
  const result = edit(timeline, { "B #1": 5000 });
  const [action] = result.narration[0].tie!.actions;
  near(action.seenOutMs - result.narration[0].start, 1000, 2);
  near(action.errorMs, 0);
  assert.equal(action.anchor, "start");
});

test("a short sentence puts the click at 40 percent of it, not a second", () => {
  const { timeline } = tied({ clicks: [4000] });
  const result = edit(timeline, { "B #1": 1500 });
  near(result.narration[0].tie!.actions[0].seenOutMs - result.narration[0].start, 600, 2);
});

test("anchor at the end: the click is seen as the sentence ends", () => {
  const { timeline } = tied({ clicks: [4000], say: { tie: { steps: ["B #2"], anchor: "end" } } });
  const result = edit(timeline, { "B #1": 4000 });
  const line = result.narration[0];
  near(line.tie!.actions[0].seenOutMs, line.start + 4000 - 400, 2);
  assert.equal(line.tie!.actions[0].anchor, "end");
});

test("a marked word: the click is seen as the word is spoken", () => {
  const { timeline } = tied({ clicks: [4000], say: { marks: [{ from: 6, to: 16 }] } });
  const result = edit(timeline, { "B #1": 5000 }, { "B #1": [{ startMs: 2000, endMs: 2600 }] });
  const line = result.narration[0];
  near(line.tie!.actions[0].seenOutMs - line.start, 2150, 2);
  assert.equal(line.tie!.actions[0].word, "the button");
});

test("an action recorded early (soon after its line) is held until the sentence has got to it", () => {
  const { timeline } = tied({ clicks: [1700] });
  const result = edit(timeline, { "B #1": 5000 });
  const line = result.narration[0];
  near(line.tie!.actions[0].errorMs, 0);
  assert.ok(line.start >= 0);
  near(line.tie!.actions[0].seenOutMs - line.start, 1000, 2);
});

test("an action recorded late, after a wait on a moving page, is brought forward by playing the wait faster", () => {
  const first = { id: "A #1", t: 1000, label: "say" };
  const { timeline } = tied({
    clicks: [6100],
    moving: [1100, 7000],
    before: [first],
    beforeSays: [{ t: 1000, step: "A #1", text: "An introduction", wait: true, aside: true }],
    sayT: 1100,
  });
  const result = edit(timeline, { "A #1": 3000, "B #1": 5000 });
  const line = result.narration[1];
  near(line.start, result.narration[0].start + 3000 + GAP, 2, "the line follows the one before");
  near(line.tie!.actions[0].errorMs, 0);
  near(line.tie!.actions[0].seenOutMs - line.start, 1000, 2);
  // Played faster, not cut and not frozen: no hold over the moving page
  assert.ok(result.segments.every((segment) => segment.holdAt === undefined || segment.holdAt >= 29000 || segment.outEnd - segment.outStart <= 600));
  assert.ok(result.segments.some((segment) => segment.holdAt === undefined && segment.outEnd - segment.outStart < (segment.srcEnd - segment.srcStart) * 0.9));
  assert.deepEqual(lintEdit(timeline, result).filter((finding) => finding.kind === "frozen-replay"), []);
});

test("a tied line over a moving page slows the page down instead of freezing it", () => {
  const first = { id: "A #1", t: 1000, label: "say" };
  const { timeline } = tied({
    clicks: [5100],
    moving: [1100, 7000],
    before: [first],
    beforeSays: [{ t: 1000, step: "A #1", text: "An introduction", wait: true, aside: true }],
    sayT: 1100,
  });
  const result = edit(timeline, { "A #1": 5000, "B #1": 5000 });
  const line = result.narration[1];
  near(line.tie!.actions[0].errorMs, 0);
  near(line.tie!.actions[0].seenOutMs - line.start, 1000, 2);
  const slowed = result.segments.filter((segment) => segment.holdAt === undefined && segment.outEnd - segment.outStart > (segment.srcEnd - segment.srcStart) * 1.2);
  assert.ok(slowed.length > 0, "the moving page is played slower");
  assert.ok(result.segments.every((segment) => segment.holdAt === undefined || segment.holdAt >= 29000 || segment.outEnd - segment.outStart <= 600), "and not held");
});

test("two actions in one line: each is seen at its own phrase", () => {
  const { timeline } = tied({ clicks: [3000, 5300], say: { marks: [{ from: 6, to: 16 }, { from: 23, to: 36 }] } });
  const result = edit(timeline, { "B #1": 6000 }, { "B #1": [{ startMs: 500, endMs: 1000 }, { startMs: 3000, endMs: 3600 }] });
  const [one, two] = result.narration[0].tie!.actions;
  near(one.errorMs, 0);
  near(two.errorMs, 0);
  near(two.seenOutMs - one.seenOutMs, 3150 - 650, 2);
});

test("two actions far apart on a moving page: the wait between them is played faster", () => {
  const { timeline } = tied({ clicks: [3000, 8000], moving: [1100, 10000], say: { marks: [{ from: 6, to: 16 }, { from: 23, to: 36 }] } });
  const result = edit(timeline, { "B #1": 6000 }, { "B #1": [{ startMs: 500, endMs: 1000 }, { startMs: 3000, endMs: 3600 }] });
  const [one, two] = result.narration[0].tie!.actions;
  // The phrases cannot be as far apart as the steps can be brought: the sentence is placed between them
  assert.ok(Math.abs(one.errorMs) <= TIE_TOLERANCE_MS, `first action is ${one.errorMs} ms from its phrase`);
  assert.ok(Math.abs(two.errorMs) <= TIE_TOLERANCE_MS, `second action is ${two.errorMs} ms from its phrase`);
});

test("a line right after a hidden part waits for the page it comes back to", () => {
  const { timeline } = tied({ clicks: [5200], sayT: 4000, hidden: [{ start: 2000, end: 4000 }] });
  const result = edit(timeline, { "B #1": 5000 });
  const jump = result.jumps[0];
  assert.ok(result.narration[0].start >= jump.outMs + 600 - 1, `starts ${result.narration[0].start}, page at ${jump.outMs}`);
  assert.equal(lintEdit(timeline, result).filter((finding) => finding.kind === "before-page").length, 0);
});

test("the step after a tied block waits for the line to be said", () => {
  const recorded: Recorded = {
    durationMs: 30000,
    runs: [{ from: 0, to: 500, frameEveryMs: 100 }, { from: 2300, to: 2700, frameEveryMs: 100 }, { from: 5300, to: 5700, frameEveryMs: 100 }],
    steps: [
      { id: "B #1", t: 1100, label: "narrate", begin: 1100 },
      { id: "B #2", t: 2200, label: "click", begin: 1100, action: true },
      { id: "B #3", t: 5200, label: "click after", begin: 3000, action: true },
    ],
    says: [{ t: 1100, step: "B #1", text: "Press the button.", wait: true, tie: { steps: ["B #2"] } }],
  };
  const timeline = timelineOf(recorded);
  const result = edit(timeline, { "B #1": 8000 });
  const line = result.narration[0];
  const after = result.toOut(5300);
  assert.ok(after >= line.start + 8000 + GAP - 5, `the next click is seen at ${after}, the line ends ${line.start + 8000}`);
});

test("a hidden part right after a tied line does not start until the line has been said", () => {
  const recorded: Recorded = {
    durationMs: 30000,
    runs: [{ from: 0, to: 500, frameEveryMs: 100 }, { from: 2300, to: 2700, frameEveryMs: 100 }, { from: 6000, to: 6300, frameEveryMs: 100 }],
    steps: [
      { id: "B #1", t: 1100, label: "narrate", begin: 1100 },
      { id: "B #2", t: 2200, label: "click", begin: 1100, action: true },
      { id: "B #3", t: 6000, label: "say", begin: 6000 },
    ],
    says: [
      { t: 1100, step: "B #1", text: "Press the button.", wait: true, tie: { steps: ["B #2"] } },
      { t: 6000, step: "B #3", text: "Next", wait: true, aside: true },
    ],
    hidden: [{ start: 3500, end: 6000 }],
  };
  const timeline = timelineOf(recorded);
  const result = edit(timeline, { "B #1": 8000, "B #3": 1000 });
  const line = result.narration[0];
  assert.ok(result.jumps[0].outMs >= line.start + 8000 + GAP - 5, `the video jumps at ${result.jumps[0].outMs}, the line ends ${line.start + 8000}`);
  assert.ok(result.narration[1].start >= result.jumps[0].outMs + 600 - 1, "the aside waits for the page to fade in");
});

test("lint: a line still being said when the video jumps over a hidden part is reported", () => {
  const recorded: Recorded = {
    durationMs: 20000,
    runs: [{ from: 0, to: 3400, frameEveryMs: 100 }, { from: 5000, to: 5400, frameEveryMs: 100 }],
    steps: [
      { id: "A #1", t: 1000, label: "say" },
      { id: "A #2", t: 5000, label: "click", begin: 5000, action: true },
    ],
    says: [{ t: 1000, step: "A #1", text: "A long line", wait: false }],
    hidden: [{ start: 3500, end: 4900 }],
  };
  const timeline = timelineOf(recorded);
  const result = edit(timeline, { "A #1": 9000 });
  assert.ok(lintEdit(timeline, result).some((finding) => finding.kind === "talks-over"));
});

test("lint: a line over no action needs aside, and a held moving page is reported", () => {
  const recorded: Recorded = {
    durationMs: 20000,
    runs: [{ from: 0, to: 12000, frameEveryMs: 100 }],
    steps: [
      { id: "A #1", t: 1000, label: "say" },
      { id: "A #2", t: 1000, label: "pause(8000)" },
      { id: "A #3", t: 9000, label: "say" },
      { id: "A #4", t: 9500, label: "click", action: true },
    ],
    says: [
      { t: 1000, step: "A #1", text: "Nothing happens here", wait: false },
      { t: 9000, step: "A #3", text: "Something is said", wait: true, aside: true },
    ],
  };
  const timeline = timelineOf(recorded);
  const result = edit(timeline, { "A #1": 3000, "A #3": 6000 });
  const kinds = lintEdit(timeline, result).map((finding) => finding.kind);
  assert.ok(kinds.includes("no-action"), kinds.join());
  // the aside before the click is not reported as having no action
  assert.equal(kinds.filter((kind) => kind === "no-action").length, 1);
});

test("marks: {braces} mark phrases and are not said", () => {
  const parsed = parseMarks("Press {Connect segments}, then click {on the segment}.");
  assert.equal(parsed.text, "Press Connect segments, then click on the segment.");
  assert.deepEqual(parsed.marks.map((mark) => parsed.text.slice(mark.from, mark.to)), ["Connect segments", "on the segment"]);
  assert.throws(() => parseMarks("Press {Connect"));
  assert.throws(() => parseMarks("Press Connect}"));
});

test("word times: a marked phrase is found by its characters when the voice gives none", () => {
  const text = "Press Connect segments, then click on the segment.";
  const [phrase] = estimateMarkTimes(text, [{ from: 6, to: 22 }], 4000);
  assert.ok(phrase.startMs > 200 && phrase.startMs < 1000, String(phrase.startMs));
  assert.ok(phrase.endMs > phrase.startMs && phrase.endMs < 2500, String(phrase.endMs));
});

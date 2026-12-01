import assert from "node:assert/strict";
import { test } from "node:test";
import { clipAt, clipBox, parseTapsFile, phoneClipLayout, resolveClip, type PlacedClip } from "./clip";
import { computeEdit } from "./edit";
import { timelineOf, voiceFor, type Recorded } from "./edit.fixtures";
import { lintEdit } from "./lint";
import type { Clip } from "./timeline";

// npm test: showClip's pure parts (validating a clip against its file, where a phone sits, what is on screen when) and what the edit makes of
// a clip stretch (kept whole, fixed in length, lines said over it, lint).

const PHONE = { width: 1080, height: 2400, seconds: 20 };

test("a clip defaults to the end of the file and takes the file's own taps", () => {
  const taps = [{ t: 4, x: 0.5, y: 0.5 }];
  const { clip, errors, warnings } = resolveClip("a.mp4", { from: 2, frame: "phone" }, { ...PHONE, taps });
  assert.deepEqual(errors, []);
  assert.deepEqual(warnings, []);
  assert.equal(clip.durationMs, 18000);
  assert.equal(clip.frame, "phone");
  assert.deepEqual(clip.taps, taps);
  assert.equal(clip.width, 1080);
});

test("options' taps replace the file's, and a clip without taps has none", () => {
  const own = [{ t: 3, x: 0.1, y: 0.2 }];
  assert.deepEqual(resolveClip("a.mp4", { taps: own, from: 1, seconds: 5 }, { ...PHONE, taps: [{ t: 9, x: 0, y: 0 }] }).clip.taps, own);
  assert.equal("taps" in resolveClip("a.mp4", {}, PHONE).clip, false);
});

test("a stretch longer than the file, a start outside it, a tap outside the picture and a line outside the stretch are errors", () => {
  assert.match(resolveClip("a.mp4", { from: 15, seconds: 10 }, PHONE).errors.join(), /needs 25\.00 s of footage/);
  assert.match(resolveClip("a.mp4", { from: 25 }, PHONE).errors.join(), /from 25 s is outside/);
  assert.match(resolveClip("a.mp4", { taps: [{ t: 1, x: 1.5, y: 0.5 }] }, PHONE).errors.join(), /fractions of the picture/);
  assert.match(resolveClip("a.mp4", { seconds: 5, says: [{ at: 5, text: "x" }] }, PHONE).errors.join(), /outside the stretch/);
  assert.match(resolveClip("a.mp4", { seconds: 5, says: [{ at: 1, text: " " }] }, PHONE).errors.join(), /no text/);
});

test("a tap too close to the start or the end of the stretch is warned about, as in an advertisement", () => {
  const { warnings } = resolveClip("a.mp4", { from: 0, seconds: 10, taps: [{ t: 0.3, x: 0.5, y: 0.5 }, { t: 9.8, x: 0.5, y: 0.5 }] }, PHONE);
  assert.equal(warnings.length, 2);
});

test("a landscape picture framed as a phone is warned about", () => {
  assert.match(resolveClip("a.mp4", { frame: "phone" }, { width: 1920, height: 1080, seconds: 10 }).warnings.join(), /landscape/);
});

test("the lines of a clip come out in order of their moments", () => {
  const { cues } = resolveClip("a.mp4", { seconds: 10, says: [{ at: 6, text: "b" }, { at: 1, text: "a" }] }, PHONE);
  assert.deepEqual(cues.map((cue) => cue.text), ["a", "b"]);
});

test("a taps file keeps t, x and y and drops the labels", () => {
  assert.deepEqual(parseTapsFile(JSON.stringify({ clip: "x", taps: [{ t: 1.5, x: 0.2, y: 0.3, label: "Stop" }] })), [{ t: 1.5, x: 0.2, y: 0.3 }]);
  assert.deepEqual(parseTapsFile("{}"), []);
});

test("a phone is as high as the area allows, in its middle, with the file's proportions", () => {
  const box = clipBox({ width: 1080, height: 2400 }, { width: 1920, height: 790 });
  assert.equal(box.h, 790);
  assert.ok(Math.abs(box.w - 355.5) < 0.01);
  assert.ok(Math.abs(box.x - (1920 - box.w) / 2) < 0.01);
  assert.equal(box.y, 0);
});

test("a wide picture is limited by the width of the area", () => {
  const box = clipBox({ width: 3000, height: 1000 }, { width: 1500, height: 790 });
  assert.equal(box.w, 1500);
  assert.equal(box.h, 500);
  assert.equal(box.y, 145);
});

const placed: PlacedClip = { t: 0, step: "C #1", file: "a.mp4", from: 4, durationMs: 10000, width: 1080, height: 2400, startMs: 2000, endMs: 12000 };

test("a clip is on screen from its start to its end, fades at both, and plays from its own start at normal speed", () => {
  assert.equal(clipAt(placed, 1999).visible, false);
  assert.equal(clipAt(placed, 12001).visible, false);
  const start = clipAt(placed, 2000);
  assert.equal(start.visible, true);
  assert.equal(start.opacity, 0);
  assert.equal(start.mediaSeconds, 4);
  assert.equal(clipAt(placed, 5000).opacity, 1);
  assert.equal(clipAt(placed, 5000).mediaSeconds, 7);
  assert.ok(clipAt(placed, 11900).opacity < 0.5);
  assert.equal(clipAt(placed, 12000).mediaSeconds, 14);
});

// ---- in the edit ----

const clipRecording = (overrides: Partial<Recorded> = {}, clip: Partial<Clip> = {}) => {
  const recorded: Recorded = {
    durationMs: 40000,
    runs: [{ from: 0, to: 600, frameEveryMs: 100 }],
    steps: [
      { id: "C #1", t: 1000, label: 'showClip("a.mp4")', begin: 500 },
      { id: "C #2", t: 25000, label: 'say("After")' },
    ],
    says: [{ t: 25000, step: "C #2", text: "After", wait: true, aside: true }],
    ...overrides,
  };
  const timeline = timelineOf(recorded);
  timeline.clips = [{ t: 1000, step: "C #1", file: "a.mp4", from: 3, durationMs: 20000, frame: "phone", width: 1080, height: 2400, ...clip }];
  return timeline;
};

test("the still page behind a clip is not cut: the stretch is as long in the video as asked", () => {
  const timeline = clipRecording();
  const edit = computeEdit(timeline, voiceFor(timeline, { "C #2": 2000 }));
  assert.equal(edit.clips.length, 1);
  const [clip] = edit.clips;
  assert.ok(Math.abs(clip.endMs - clip.startMs - 20000) < 5, `${clip.endMs - clip.startMs}`);
  // Without the clip the 20 s of stillness is shortened to a fraction of a second
  const without = { ...timeline, clips: [] };
  assert.ok(computeEdit(without, voiceFor(without, { "C #2": 2000 })).durationMs < edit.durationMs - 15000);
});

test("lines said at moments of the clip start at those moments and nothing is lengthened", () => {
  const timeline = clipRecording({
    steps: [
      { id: "C #1", t: 1000, label: 'showClip("a.mp4")', begin: 500 },
      { id: "C #2", t: 4000, label: 'say("One")' },
      { id: "C #3", t: 11000, label: 'say("Two")' },
      { id: "C #4", t: 25000, label: 'say("After")' },
    ],
    says: [
      { t: 4000, step: "C #2", text: "One", wait: false, aside: true },
      { t: 11000, step: "C #3", text: "Two", wait: false, aside: true },
      { t: 25000, step: "C #4", text: "After", wait: true, aside: true },
    ],
  });
  const edit = computeEdit(timeline, voiceFor(timeline, { "C #2": 5000, "C #3": 6000, "C #4": 2000 }));
  const [clip] = edit.clips;
  const one = edit.narration.find((line) => line.step === "C #2")!;
  const two = edit.narration.find((line) => line.step === "C #3")!;
  assert.ok(Math.abs(one.start - (clip.startMs + 3000)) < 5);
  assert.ok(Math.abs(two.start - (clip.startMs + 10000)) < 5);
  assert.ok(Math.abs(clip.endMs - clip.startMs - 20000) < 5);
  assert.deepEqual(lintEdit(timeline, edit).filter((finding) => finding.kind.startsWith("clip")), []);
});

test("a line that is waited for over a clip lengthens it, which the lint reports", () => {
  const timeline = clipRecording({
    steps: [
      { id: "C #1", t: 1000, label: 'showClip("a.mp4")', begin: 500 },
      { id: "C #2", t: 4000, label: 'say("One")' },
      { id: "C #3", t: 6000, label: 'say("Two")' },
      { id: "C #4", t: 25000, label: 'say("After")' },
    ],
    says: [
      { t: 4000, step: "C #2", text: "One", wait: false, aside: true },
      { t: 6000, step: "C #3", text: "Two", wait: false, aside: true },
      { t: 25000, step: "C #4", text: "After", wait: true, aside: true },
    ],
  });
  const edit = computeEdit(timeline, voiceFor(timeline, { "C #2": 9000, "C #3": 9000, "C #4": 2000 }));
  const kinds = lintEdit(timeline, edit).map((finding) => finding.kind);
  assert.ok(kinds.includes("clip-length"), kinds.join());
});

test("a line still being said when the clip ends is reported", () => {
  const timeline = clipRecording({
    steps: [
      { id: "C #1", t: 1000, label: 'showClip("a.mp4")', begin: 500 },
      { id: "C #2", t: 20000, label: 'say("Late")' },
      { id: "C #3", t: 40000, label: 'say("After")' },
    ],
    says: [
      { t: 20000, step: "C #2", text: "Late", wait: false, aside: true },
      { t: 40000, step: "C #3", text: "After", wait: true, aside: true },
    ],
    durationMs: 41000,
  });
  const edit = computeEdit(timeline, voiceFor(timeline, { "C #2": 8000, "C #3": 2000 }));
  assert.ok(lintEdit(timeline, edit).some((finding) => finding.kind === "clip-overrun"));
});

test("a clip waits for the line before it, as showPdf does", () => {
  const timeline = clipRecording({
    steps: [
      { id: "C #1", t: 600, label: 'say("Before")' },
      { id: "C #2", t: 1000, label: 'showClip("a.mp4")', begin: 500 },
      { id: "C #3", t: 25000, label: 'say("After")' },
    ],
    says: [
      { t: 600, step: "C #1", text: "Before", wait: false, aside: true },
      { t: 25000, step: "C #3", text: "After", wait: true, aside: true },
    ],
  });
  timeline.clips![0].step = "C #2";
  const edit = computeEdit(timeline, voiceFor(timeline, { "C #1": 5000, "C #3": 2000 }));
  const before = edit.narration.find((line) => line.step === "C #1")!;
  assert.ok(edit.clips[0].startMs >= before.start + before.durationMs, `${edit.clips[0].startMs} < ${before.start + before.durationMs}`);
});

test("a clip in a hidden part is not shown", () => {
  const timeline = clipRecording({ hidden: [{ start: 500, end: 30000 }] });
  assert.equal(computeEdit(timeline, voiceFor(timeline, {})).clips.length, 0);
});

// ---- a hidden part from the very start of the recording ----

test("a hidden part from the very start leaves no jump and no wait for a page to fade in over the first line", () => {
  const recorded: Recorded = {
    durationMs: 12000,
    runs: [{ from: 0, to: 600, frameEveryMs: 100 }, { from: 3000, to: 3400, frameEveryMs: 100 }],
    steps: [{ id: "A #1", t: 3500, label: 'say("First")' }],
    says: [{ t: 3500, step: "A #1", text: "First", wait: true, aside: true }],
    hidden: [{ start: 0, end: 3000 }],
  };
  const timeline = timelineOf(recorded);
  const result = computeEdit(timeline, voiceFor(timeline, { "A #1": 2000 }));
  assert.deepEqual(result.jumps, []);
  const line = result.narration[0];
  // The video begins on the page it comes back to, and the line starts where its step is
  assert.ok(Math.abs(line.start - result.toOut(3500)) < 5, `${line.start} vs ${result.toOut(3500)}`);
  assert.deepEqual(lintEdit(timeline, result).filter((finding) => finding.kind === "before-page"), []);
  // Later in the recording the same hidden part would be a jump with a fade to wait for
  const later = timelineOf({ ...recorded, runs: [{ from: 0, to: 6000, frameEveryMs: 100 }], hidden: [{ start: 1000, end: 3000 }] });
  const jumped = computeEdit(later, voiceFor(later, { "A #1": 2000 }));
  assert.equal(jumped.jumps.length, 1);
});

test("a phone clip fills the frame's height below the header with a margin, the phone on the right and the text box on the left", () => {
  const frame = { width: 1920, height: 1080, headerHeight: 78 };
  const { screen, text } = phoneClipLayout({ width: 1080, height: 2400 }, frame);
  // Fills the height: more than 85 % of what is below the header, and it fits with its bezel inside the frame
  assert.ok(screen.h > 0.85 * (frame.height - frame.headerHeight), `height ${screen.h}`);
  assert.ok(screen.y - 18 >= frame.headerHeight && screen.y + screen.h + 18 <= frame.height);
  assert.ok(Math.abs(screen.w / screen.h - 1080 / 2400) < 0.002);
  // On the right, with the whole phone in the frame, and the text to the left of it, not under it
  assert.ok(screen.x > frame.width / 2 && screen.x + screen.w + 18 < frame.width);
  assert.ok(text.left + text.width < screen.x - 18 && text.width > 600);
});

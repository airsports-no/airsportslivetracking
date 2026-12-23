import assert from "node:assert/strict";
import { test } from "node:test";
import { focusWindow, TAP_LEAD_MS, TAP_TAIL_MS, tapMarks, tapPosition, tapProblems } from "./ad";

// npm test: the touches drawn on a phone recording (the `taps` option of a video scene), the pure part.

test("a tap shows a closing ring, then a ripple, then nothing", () => {
  const taps = [{ t: 10, x: 0.5, y: 0.25 }];
  assert.deepEqual(tapMarks(taps, 9), []);
  const before = tapMarks(taps, 10 - TAP_LEAD_MS / 2000);
  assert.equal(before.length, 1);
  assert.equal(before[0].phase, "approach");
  assert.ok(Math.abs(before[0].progress - 0.5) < 1e-6);
  const after = tapMarks(taps, 10 + TAP_TAIL_MS / 2000);
  assert.equal(after[0].phase, "ripple");
  assert.ok(Math.abs(after[0].progress - 0.5) < 1e-6);
  assert.deepEqual(tapMarks(taps, 10 + TAP_TAIL_MS / 1000 + 0.01), []);
  assert.deepEqual(tapMarks(undefined, 10), []);
});

test("two taps close together are both drawn", () => {
  const marks = tapMarks([{ t: 5, x: 0.1, y: 0.1 }, { t: 5.3, x: 0.9, y: 0.9 }], 5.2);
  assert.deepEqual(marks.map((mark) => mark.phase).sort(), ["approach", "ripple"]);
});

test("a tap follows the focus: it is placed in the shown window", () => {
  const picture = { width: 1080, height: 2400 };
  // The whole picture in a box of 540 px: halved
  const whole = focusWindow(undefined, picture, 1080 / 2400);
  const half = tapPosition({ x: 0.5, y: 0.25 }, picture, whole, 540);
  assert.ok(Math.abs(half.x - 270) < 0.5 && Math.abs(half.y - 300) < 0.5);
  // The top half of it pushed in on: the same spot is twice as far down in the box and the box shows it larger
  const top = focusWindow({ x: 0, y: 0, width: 1, height: 0.5 }, picture, 1080 / 2400);
  const pushed = tapPosition({ x: 0.5, y: 0.25 }, picture, top, 540);
  assert.ok(pushed.x > 0 && pushed.x < 540 && pushed.y > 0 && pushed.y < 1200);
});

test("taps need time before and after in the scene, and must be inside the picture", () => {
  assert.deepEqual(tapProblems([{ t: 4, x: 0.5, y: 0.5 }], 2, 1, 3), { errors: [], warnings: [] });
  const early = tapProblems([{ t: 2.3, x: 0.5, y: 0.5 }], 2, 1, 3);
  assert.equal(early.warnings.length, 1);
  const late = tapProblems([{ t: 4.9, x: 0.5, y: 0.5 }], 2, 1, 3);
  assert.equal(late.warnings.length, 1);
  // Speed counts: 2x plays 1.5 s of file in 0.75 s
  assert.equal(tapProblems([{ t: 3.5, x: 0.5, y: 0.5 }], 2, 2, 2).warnings.length, 1);
  // A tap outside the stretch shown is not judged
  assert.deepEqual(tapProblems([{ t: 20, x: 0.5, y: 0.5 }], 2, 1, 3), { errors: [], warnings: [] });
  assert.equal(tapProblems([{ t: 3, x: 1.5, y: 0.5 }], 2, 1, 3).errors.length, 1);
});

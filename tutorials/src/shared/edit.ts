import { CAMERA } from "./camera";
import type { PlacedClip } from "./clip";
import { DEFAULT_EDIT, isHidden, type OverlayPosition, type Say, type Timeline } from "./timeline";
import type { Pause } from "./captions";
import { parseMarks, type Mark } from "./marks";
import { addedLineKeys, addedOverlayKeys, type Timing, type Voice } from "./timing";
import { estimateMarkTimes } from "./word-times";

// Which parts of the recording make it into the video, at what speed, and where the narration goes. Anything
// happening (the screen changing, an action, a highlight, a pause) keeps a stretch; the still stretches between them
// are shortened, so loading pages and hesitation disappear. The timing file (timing.ts) then speeds stretches up or
// down and holds or shortens the picture before steps. Last, the narration is placed at its say() steps, and the
// picture is held still where a line needs more time than the recording gives it: before the next step when the line
// is waited for, and before the next line, so lines never overlap.

// A stretch of the recording shown from outStart to outEnd (at another speed when the lengths differ), or a hold: the
// picture at srcStart (= srcEnd) held still, for something at holdAt in the recording
export type Segment = { srcStart: number; srcEnd: number; outStart: number; outEnd: number; holdAt?: number };

// One action of a line tied to its block (narrate()): where it is seen in the video against where the sentence says it
export type PlacedAction = {
  step: string;
  label: string;
  // Where it is seen in the recording, and in the video (its first visible moment: the click, the highlight, the first
  // change of the screen)
  seenSrcMs: number;
  seenOutMs: number;
  // Where the sentence says it: the line's start plus offsetMs, and what the offset comes from
  targetOutMs: number;
  offsetMs: number;
  anchor: "word" | "start" | "end" | "ms";
  word?: string;
  // seenOutMs - targetOutMs: positive is seen later than the sentence says it
  errorMs: number;
};

// A narration line where it is in the video
export type PlacedLine = {
  step: string;
  start: number;
  durationMs: number;
  text: string;
  // Missing until the line's voice has been made (npm run narrate): then its length is estimated
  file?: string;
  pauses: Pause[];
  // A line that is not about an action, said so in the script (say(..., { aside: true }))
  aside?: boolean;
  // A line tied to the steps of its block (narrate()): where each action is seen. delayMs is the timing file's nudge of the tie
  tie?: { actions: PlacedAction[]; nudgeMs: number; wait: boolean };
};

// A chapter where it starts in the video, recorded (chapter()) or added in the timing file
export type PlacedChapter = { t: number; title: string };

// A text overlay where it appears in the video, recorded (overlay()) or added in the timing file
export type PlacedOverlay = {
  step: string;
  start: number;
  durationMs: number;
  text: string;
  title?: string;
  position: OverlayPosition;
};

export type Edit = {
  segments: Segment[];
  durationMs: number;
  // Where a hidden part was cut out (video time): the picture crossfades there
  jumps: { outMs: number; fromSrcMs: number }[];
  narration: PlacedLine[];
  chapters: PlacedChapter[];
  overlays: PlacedOverlay[];
  // Clips shown over the page (showClip), where they are in the video
  clips: PlacedClip[];
  // Steps in the timing file that the recording does not have, and say() lines without a voice yet
  warnings: string[];
  // Recording time to video time (something at a held moment shows after the hold), and back
  toOut: (srcMs: number) => number;
  toSrc: (outMs: number) => number;
};

// How long around an event counts as "something happening"
const SCREEN_CHANGE_AFTER_MS = 350;
// The recording keeps the page still for this long before each step, while the camera and cursor travel to the
// target, and pauses this long after it, so the steps do not follow each other too fast. Both are kept in the video.
export const STEP_LEAD_MS = CAMERA.transitionMs + 150;
export const STEP_PAUSE_AFTER_MS = 900;
const ACTION_BEFORE_MS = STEP_LEAD_MS;
const ACTION_AFTER_MS = STEP_PAUSE_AFTER_MS;
// Silence between two narration lines
export const NARRATION_GAP_MS = 300;

// Tied lines (narrate()): where in the sentence an action is seen
// - no phrase marked: this far into the sentence (but at most this share of it), so the viewer hears what is about to
//   happen and then sees it
export const TIE_START_MS = 1000;
export const TIE_START_SHARE = 0.4;
// - anchor "end": this long before the sentence ends
export const TIE_END_BEFORE_MS = 400;
// - a marked phrase: this far into it (or half of it, if shorter)
export const TIE_PHRASE_LEAD_MS = 150;
// An action seen further than this from where the sentence says it is reported (lint)
export const TIE_TOLERANCE_MS = 500;
// A line right after a hidden part starts only when the page has faded in: the crossfade (Screen.tsx JUMP_FADE_MS) and a moment
export const JUMP_FADE_MS = 500;
export const AFTER_HIDDEN_LINE_MS = JUMP_FADE_MS + 100;
// To bring an action closer to where the sentence says it, a stretch before it is played faster, up to this speed...
export const TIE_MAX_SPEED = 6;
// ...and to give it more time, a moving page is played slower, down to this speed over at most TIE_SLOW_SRC_MS of the
// recording before it (a still page is held; a replay held still is a frozen replay, which is reported)
export const TIE_MIN_SPEED = 0.5;
export const TIE_SLOW_SRC_MS = 4000;
// A page that changed in all but one of the last ten half seconds is moving (a running replay), not still
const MOVING_BINS = 10;
const MOVING_BIN_MS = 500;
// The recorder waits up to 4 s (record.ts STILL_MAX_WAIT_MS) for a page to stand still before it acts anyway: a page that
// took this long (gaps in a replay's frames can end the wait early) was moving
export const STILL_WAIT_MOVING_MS = 2500;
// The length of a line whose voice has not been made yet
const ESTIMATED_MS_PER_CHAR = 65;

type Interval = [number, number];

function merge(intervals: Interval[]): Interval[] {
  const sorted = intervals.filter(([a, b]) => b > a).sort((a, b) => a[0] - b[0]);
  const merged: Interval[] = [];
  for (const [start, end] of sorted) {
    const last = merged[merged.length - 1];
    if (last && start <= last[1]) last[1] = Math.max(last[1], end);
    else merged.push([start, end]);
  }
  return merged;
}

const subtract = (pieces: Interval[], [cutStart, cutEnd]: Interval): Interval[] =>
  pieces.flatMap(([a, b]): Interval[] =>
    cutEnd <= a || cutStart >= b ? [[a, b]] : ([[a, cutStart], [cutEnd, b]] as Interval[]).filter(([x, y]) => y > x),
  );

// The first visible moment of a step (by its index in timeline.steps): the click or typing, the highlight or overlay, or
// the first change of the screen after it
export function stepSeenMoment(timeline: Timeline, index: number): number {
  const step = timeline.steps[index];
  const following = timeline.steps[index + 1];
  const upper = Math.min(Math.max(following?.begin ?? following?.t ?? step.t + 3000, step.t + 300), step.t + 4000);
  const action = timeline.actions.find((item) => item.t >= step.t - 30 && item.t <= upper);
  if (action) return action.t;
  const highlight = timeline.highlights.find((item) => item.t >= step.t - 30 && item.t <= step.t + 400);
  if (highlight) return highlight.t;
  const overlay = (timeline.overlays ?? []).find((item) => item.step === step.id);
  if (overlay) return overlay.t;
  const frame = timeline.frames.find((item) => item.t > step.t + 30);
  return frame && frame.t < step.t + 3000 ? frame.t : step.t;
}

// A page that never stands still, such as a running replay: the recorder waited the full time for it to be still before the
// step that follows (t - begin includes the camera's lead), or it has changed continuously for the last few seconds (a toast
// or a menu opening changes for a moment only)
export function pageIsMoving(timeline: Timeline, srcMs: number): boolean {
  const step = timeline.steps.find((item) => item.t >= srcMs - 1 && item.t - srcMs <= STEP_LEAD_MS + 2);
  if (step?.begin !== undefined && step.t - step.begin - STEP_LEAD_MS >= STILL_WAIT_MOVING_MS) return true;
  const bins = Array.from({ length: MOVING_BINS }, (_, bin) => srcMs - (bin + 1) * MOVING_BIN_MS);
  return bins.filter((from) => timeline.frames.some((frame) => frame.t >= from && frame.t < from + MOVING_BIN_MS)).length >= MOVING_BINS - 1;
}

export function activeIntervals(timeline: Timeline): Interval[] {
  const intervals: Interval[] = [
    ...timeline.frames.map((frame): Interval => [frame.t, frame.t + SCREEN_CHANGE_AFTER_MS]),
    ...timeline.actions.map((action): Interval => [action.t - ACTION_BEFORE_MS, action.t + ACTION_AFTER_MS]),
    ...timeline.highlights.map((item): Interval => [item.t, item.t + item.durationMs]),
    ...(timeline.overlays ?? []).map((item): Interval => [item.t, item.t + item.durationMs]),
    ...timeline.holds.map((item): Interval => [item.t, item.t + item.durationMs]),
    // A clip plays for its whole stretch: the still page behind it must not be cut
    ...(timeline.clips ?? []).map((item): Interval => [item.t, item.t + item.durationMs]),
  ];
  return merge(intervals.map(([a, b]): Interval => [Math.max(0, a), Math.min(timeline.durationMs, b)]));
}

// Where something added before a step goes in the recording: where the camera starts moving to the step, though not
// before the step ahead of it
export function stepAnchor(timeline: Timeline, id: string): number | undefined {
  const index = timeline.steps.findIndex((step) => step.id === id);
  if (index < 0) return undefined;
  return Math.max(timeline.steps[index - 1]?.t ?? 0, timeline.steps[index].t - STEP_LEAD_MS);
}

// Where something added before a step comes in the order of the steps: just before that step, so it stays after the
// step ahead even when stepAnchor puts both at the same moment (steps closer together than STEP_LEAD_MS)
export function stepOrder(timeline: Timeline, id: string): number {
  return timeline.steps.findIndex((step) => step.id === id) - 0.5;
}

// The timing file's added narration lines as say() lines at their steps (named by addedLineKeys), with what the
// timing file says about each, the step they are added before (at) and their place among the steps (order)
export function addedSays(timeline: Timeline, timing: Timing): (Say & { delayMs?: number; at: string; order: number })[] {
  const lines = timing.lines ?? [];
  const keys = addedLineKeys(lines);
  return lines.flatMap((line, index) => {
    const t = stepAnchor(timeline, line.at);
    return t === undefined
      ? []
      : [{
          t,
          step: keys[index],
          text: line.text,
          wait: line.wait ?? true,
          delayMs: line.delayMs,
          at: line.at,
          order: stepOrder(timeline, line.at),
        }];
  });
}

export function computeEdit(timeline: Timeline, voice: Voice = { lines: {} }, timing: Timing = {}): Edit {
  if (!timeline.steps) throw new Error(`${timeline.name} was recorded before narration was added afterwards: record it again`);
  const { minGapMs, keepGapMs, clickHoldMs } = { ...DEFAULT_EDIT, ...timeline.edit, ...timing.edit };
  const warnings: string[] = [];
  const steps = new Map(timeline.steps.map((step, index) => [step.id, { ...step, index }]));
  const changes = Object.entries(timing.steps ?? {}).filter(([id]) => {
    if (!steps.has(id)) warnings.push(`The timing file names a step the recording does not have: ${id}`);
    return steps.has(id);
  });
  // Where the camera starts moving to a step: the page is still from there on
  const leadOf = (id: string) => Math.max(0, steps.get(id)!.t - STEP_LEAD_MS);

  // Kept stretches: the active ones, plus each gap in full if short or shortened to keepGapMs (half on each side, so
  // the cut falls in the middle of the stillness)
  const kept: Interval[] = [];
  let cursor = 0;
  for (const [start, end] of [...activeIntervals(timeline), [timeline.durationMs, timeline.durationMs] as Interval]) {
    const gap = start - cursor;
    if (gap > minGapMs) {
      kept.push([cursor, cursor + keepGapMs / 2], [start - keepGapMs / 2, start]);
    } else if (gap > 0) {
      kept.push([cursor, start]);
    }
    kept.push([start, end]);
    cursor = Math.max(cursor, end);
  }
  // Hidden parts (startHidden/endHidden) go entirely, whatever happens in them
  const hidden = merge((timeline.hidden ?? []).map((part): Interval => [part.start, part.end]));
  let pieces = hidden.reduce(subtract, merge(kept));
  // Shortened waits: the last |holdMs| of what is kept before the step's lead
  for (const [id, change] of changes) {
    let remaining = -(change.holdMs ?? 0);
    const lead = leadOf(id);
    for (const [a, b] of [...pieces].reverse()) {
      if (remaining <= 0) break;
      if (a >= lead) continue;
      const end = Math.min(b, lead);
      const cut = Math.min(remaining, end - a);
      pieces = subtract(pieces, [end - cut, end]);
      remaining -= cut;
    }
  }

  // Speeds: each change from its step's lead to the lead of its `until` step (the next step by default)
  const speeds = changes
    .filter(([, change]) => change.speed && change.speed > 0 && change.speed !== 1)
    .map(([id, change]) => {
      const until = change.until ?? timeline.steps[steps.get(id)!.index + 1]?.id;
      if (change.until && !steps.has(change.until)) warnings.push(`${id}: speed until a step the recording does not have: ${change.until}`);
      const end = until && steps.has(until) ? leadOf(until) : timeline.durationMs;
      return { start: leadOf(id), end, speed: change.speed! };
    });
  // Stretches played faster or slower to put an action where its sentence says it (narrate()), on top of the timing file's
  const extras: { start: number; end: number; factor: number }[] = [];
  const speedAt = (src: number) => speeds.filter(({ start, end }) => src >= start && src < end).pop()?.speed ?? 1;
  const extraAt = (src: number) =>
    extras.reduce((factor, item) => (src >= item.start && src < item.end ? factor * item.factor : factor), 1);
  let runs: { start: number; end: number; speed: number }[] = [];
  const buildRuns = () => {
    const boundaries = [...speeds, ...extras].flatMap(({ start, end }) => [start, end]);
    runs = pieces.flatMap(([a, b]) => {
      const cuts = [a, ...boundaries.filter((point) => point > a && point < b).sort((x, y) => x - y), b];
      return cuts.slice(0, -1).map((start, index) => ({ start, end: cuts[index + 1], speed: speedAt(start) * extraAt(start) }));
    });
  };
  buildRuns();

  // Held moments: the picture stops at `at` (in the recording) for ms. Anything at or after `at` shows after the hold.
  const holds: { at: number; ms: number }[] = [];
  let segments: Segment[] = [];
  const layOut = () => {
    const sorted = holds.map((item, index) => ({ ...item, index })).sort((x, y) => x.at - y.at || x.index - y.index);
    segments = [];
    let out = 0;
    let next = 0;
    // A hold in a cut stretch shows the picture the video jumps to
    const pushHold = (frame: number) => {
      const { at, ms } = sorted[next++];
      segments.push({ srcStart: frame, srcEnd: frame, outStart: out, outEnd: (out += ms), holdAt: at });
    };
    for (const run of runs) {
      while (next < sorted.length && sorted[next].at < run.start) pushHold(run.start);
      let cursor = run.start;
      while (next < sorted.length && sorted[next].at < run.end) {
        const at = sorted[next].at;
        if (at > cursor) {
          segments.push({ srcStart: cursor, srcEnd: at, outStart: out, outEnd: (out += (at - cursor) / run.speed) });
          cursor = at;
        }
        pushHold(at);
      }
      segments.push({ srcStart: cursor, srcEnd: run.end, outStart: out, outEnd: (out += (run.end - cursor) / run.speed) });
    }
    const last = runs.length ? runs[runs.length - 1].end : 0;
    while (next < sorted.length) pushHold(last);
  };
  layOut();

  const toOut = (srcMs: number) => {
    for (const segment of segments) {
      if (segment.holdAt !== undefined) {
        if (srcMs < segment.holdAt) return segment.outStart;
        continue;
      }
      // In a cut stretch: where the video jumps over it
      if (srcMs < segment.srcStart) return segment.outStart;
      if (srcMs < segment.srcEnd) {
        const rate = (segment.outEnd - segment.outStart) / (segment.srcEnd - segment.srcStart);
        return segment.outStart + (srcMs - segment.srcStart) * rate;
      }
    }
    return segments.length ? segments[segments.length - 1].outEnd : 0;
  };
  const toSrc = (outMs: number) => {
    for (const segment of segments) {
      if (outMs < segment.outEnd) {
        if (segment.holdAt !== undefined) return segment.srcStart;
        const rate = (segment.srcEnd - segment.srcStart) / (segment.outEnd - segment.outStart);
        return segment.srcStart + Math.max(0, outMs - segment.outStart) * rate;
      }
    }
    return segments.length ? segments[segments.length - 1].srcEnd : 0;
  };
  const hold = (at: number, ms: number) => {
    if (ms <= 0) return;
    holds.push({ at, ms });
    layOut();
  };
  for (const [id, change] of changes) hold(leadOf(id), change.holdMs ?? 0);
  for (const item of timing.overlays ?? []) {
    if (item.wait) {
      const t = stepAnchor(timeline, item.at);
      if (t !== undefined) hold(t, item.durationMs ?? 3500);
    }
  }
  // A click on the page is held for a moment as it was clicked: the page's reaction (a panel opening, a list moving)
  // shows a moment later, so the click is seen on what was clicked. Not on the map (its box is the whole map), where
  // the site marks a click itself. Just after the click, so the cursor presses at the start of the hold.
  for (const action of timeline.actions) {
    const onMap = action.box !== undefined && action.box.width * action.box.height > 250000;
    if (action.kind === "click" && !onMap && !isHidden(timeline, action.t)) hold(action.t + 1, clickHoldMs);
  }

  // The narration, step by step as the script ran: a line starts once the one before has been said, and after a line
  // that is waited for, the next step (its camera move) starts only once it has been said
  const narration: PlacedLine[] = [];
  const says = new Map(timeline.says.map((say) => [say.step, say]));
  for (const line of timing.lines ?? []) {
    if (!steps.has(line.at)) warnings.push(`The timing file adds a line at a step the recording does not have: ${line.at}`);
  }
  const afterLineOf = (step: { id: string; label: string }) =>
    timing.steps?.[step.id]?.afterLine ?? (step.label.startsWith("showPdf(") || step.label.startsWith("showClip("));

  // ---- Lines tied to their action (narrate()). The voice is never changed in speed: the sentence starts where the
  // action's place in it (a marked phrase, or shortly after its start) puts it, and the picture is made to show the action
  // there: a stretch before it is played faster when the action would come early, and a moving page is played slower (a
  // still one held) when it would come before the sentence has got that far.
  const stepIndex = new Map(timeline.steps.map((step, index) => [step.id, index]));
  const blockOf = new Map<string, string>();
  for (const say of timeline.says) for (const id of say.tie?.steps ?? []) blockOf.set(id, say.step);
  const seenMoment = (id: string) => stepSeenMoment(timeline, stepIndex.get(id)!);
  const isMoving = (srcMs: number) => pageIsMoving(timeline, srcMs);
  // The length in the video of the stretch [a, b] of the recording as it is played (holds in it do not count)
  const playLength = (a: number, b: number) =>
    segments.reduce((sum, segment) => {
      if (segment.holdAt !== undefined || segment.srcEnd <= a || segment.srcStart >= b) return sum;
      const overlap = Math.min(b, segment.srcEnd) - Math.max(a, segment.srcStart);
      return sum + (overlap * (segment.outEnd - segment.outStart)) / (segment.srcEnd - segment.srcStart);
    }, 0);
  // Plays [a, b] faster so that what follows it comes gainMs earlier (as far as TIE_MAX_SPEED allows)
  const speedUp = (a: number, b: number, gainMs: number) => {
    if (!(b > a)) return;
    const length = playLength(a, b);
    const gain = Math.min(gainMs, length * (1 - 1 / TIE_MAX_SPEED));
    if (!(gain > 5)) return;
    extras.push({ start: a, end: b, factor: length / (length - gain) });
    buildRuns();
    layOut();
  };
  // Gives what follows `at` ms more time before it: a moving page is played slower in the stretch before `at`, a still one
  // is held (and a moving one too when slowing is not enough)
  // stillAt: where a still page is held (just before the action it waits for, where the screen has settled: a dialog that
  // opens after the camera started moving to its button is on it), by default at stretchEnd
  const delayAt = (stretchEnd: number, floor: number, ms: number, stillAt = stretchEnd) => {
    if (!(ms > 0)) return;
    // Not inside a hidden part (a hold there would show the new page before the crossfade, and the old one again after it): at
    // its end, so the video jumps first and the new page is what is held
    const hiddenPart = (timeline.hidden ?? []).find((part) => stretchEnd >= part.start && stretchEnd <= part.end);
    const at = hiddenPart ? hiddenPart.end + 1 : stretchEnd;
    // ...and a still page is not held inside one either
    const stillHold = (timeline.hidden ?? []).some((part) => stillAt >= part.start && stillAt <= part.end) ? at : stillAt;
    let rest = ms;
    if (isMoving(at + STEP_LEAD_MS)) {
      const from = Math.max(floor, at - TIE_SLOW_SRC_MS);
      const length = at > from ? playLength(from, at) : 0;
      if (length > 300) {
        const factor = Math.max(TIE_MIN_SPEED, length / (length + ms));
        extras.push({ start: from, end: at, factor });
        buildRuns();
        layOut();
        rest = ms - (length / factor - length);
      }
    }
    if (rest > 5) hold(rest === ms ? (hiddenPart ? at : Math.max(stillHold, at)) : at, rest);
  };
  // A hidden part that ended just before a line: the page it comes back to fades in over the last picture before it
  // (A hidden part from the very start of the recording has nothing to fade in over: the video begins on the page it comes back to)
  const afterHiddenFloor = (srcMs: number) => {
    const part = (timeline.hidden ?? []).find((item) => item.start > 0 && srcMs >= item.end - 1 && srcMs - item.end <= 1000);
    return part ? toOut(part.end) + AFTER_HIDDEN_LINE_MS : -Infinity;
  };
  // Aligns the picture to a tied line and returns where it starts. offsets: ms into the sentence where each action goes
  let alignFloor = 0;
  const placeTie = (
    say: Say,
    offsets: { id: string; offsetMs: number; anchor: PlacedAction["anchor"]; word?: string }[],
    delay: number,
    followers: string[],
    previousEndMs: number,
  ) => {
    const sayOut = toOut(say.t);
    const earliest = Math.max(previousEndMs + NARRATION_GAP_MS, sayOut, afterHiddenFloor(say.t));
    const seen = offsets.map(({ id }) => seenMoment(id));
    // Where the camera starts moving to each action, but after the action before it
    const leadSrc = offsets.map(({ id }, index) =>
      Math.max(index > 0 ? seen[index - 1] + 1 : 0, timeline.steps[stepIndex.get(id)!].t - STEP_LEAD_MS),
    );
    let start = earliest;
    offsets.forEach((item, index) => {
      const offset = item.offsetMs - delay;
      const target = index === 0 ? earliest + offset : start + offset;
      const floor = index === 0 ? Math.max(say.t, alignFloor) : seen[index - 1] + ACTION_AFTER_MS;
      const difference = target - toOut(seen[index]);
      // A hidden part between where the camera starts moving and the action (the step comes right after it): the picture is held
      // on the page the video comes back to, after the jump, not before it on the page it leaves
      const cameFrom = (timeline.hidden ?? []).filter((part) => part.end > leadSrc[index] && part.end <= seen[index]).at(-1);
      if (difference > 0) delayAt(cameFrom ? cameFrom.end + 1 : leadSrc[index], floor, difference, seen[index] - 1);
      else if (difference < 0) speedUp(floor, leadSrc[index], -difference);
      if (index === 0) start = toOut(seen[0]) - offset;
    });
    // Two steps cannot follow each other faster than the recording took (the camera's lead and the pause after a click): when the
    // phrases are closer than that, the sentence is placed between the two, so that none is seen more than half the difference
    // from its phrase
    if (offsets.length > 1) {
      const errors = offsets.map((item, index) => toOut(seen[index]) - (start + item.offsetMs - delay));
      start = Math.max(earliest, start + (Math.max(...errors) + Math.min(...errors)) / 2);
    }
    const all = [...offsets.map((item) => item.id), ...followers];
    alignFloor = Math.max(alignFloor, ...all.map((id) => seenMoment(id) + ACTION_AFTER_MS));
    return { start, seen };
  };

  // The recorded steps and the added lines, in the order they happen: an added line comes before its step, and after
  // the step ahead of it even when both are at the same moment
  const added = addedSays(timeline, timing);
  const events = [
    ...timeline.steps.map((step, index) => ({ t: step.t, order: index, step, added: undefined })),
    ...added.map((line) => ({ t: line.t, order: line.order, step: undefined, added: line })),
  ].sort((a, b) => a.t - b.t || a.order - b.order);
  let previousEnd = -Infinity;
  let waitedFor: number | null = null;
  // The line before ended this way: a wait for it over a moving page is a slowing down, not a freeze
  let lastLineTied = false;
  // After the last step of a tied block the next step waits for its line (unless the block said wait: false)
  const waitAfterBlock = new Map<string, number>();
  let previousT = 0;
  // Where the first recorded line at each moment of the recording starts, and the first added line before each step: a
  // chapter there starts with it
  const lineStarts = new Map<number, number>();
  // The lines made by narrate() or marked aside, by the moment they were said: the recorder's chapter() and the line after it
  // can be a millisecond apart, and the chapter starts with its first line all the same
  const newLineStarts = new Map<string, number>();
  const addedLineStarts = new Map<string, number>();
  // A hidden part that starts right after a tied line, or an aside, that is waited for: the line is finished before the picture
  // jumps over it (the steps in a hidden part do not wait)
  const hiddenStarts = (timeline.hidden ?? []).map((part) => part.start).sort((a, b) => a - b);
  let nextHidden = 0;
  let lastLineAside = false;
  for (const event of events) {
    while (nextHidden < hiddenStarts.length && hiddenStarts[nextHidden] <= event.t) {
      const start = hiddenStarts[nextHidden++];
      if (waitedFor !== null && Number.isFinite(waitedFor) && (lastLineTied || lastLineAside) && start - 1 >= previousT) {
        delayAt(start - 1, Math.max(alignFloor, previousT), waitedFor + NARRATION_GAP_MS - toOut(start - 1));
      }
    }
    const say = event.added ?? (event.step && says.get(event.step.id));
    const inBlock = event.step ? blockOf.has(event.step.id) : false;
    // A step that waits for the line before: after one that is waited for, or that is set to (afterLine; showPdf by
    // default, as it changes the whole view). The steps of a tied block are placed by their line instead
    const waitsFor = event.step && !say && !inBlock ? (afterLineOf(event.step) ? previousEnd : waitedFor) : null;
    // Not in a hidden part: the hold would land where the video comes back
    if (event.step && waitsFor !== null && Number.isFinite(waitsFor) && !isHidden(timeline, event.step.t)) {
      const lead = Math.max(previousT, event.step.t - STEP_LEAD_MS);
      const ms = Math.max(waitsFor, waitedFor ?? -Infinity) + NARRATION_GAP_MS - toOut(lead);
      if (lastLineTied) delayAt(lead, Math.max(alignFloor, previousT), ms, Math.max(lead, stepSeenMoment(timeline, stepIndex.get(event.step.id)!) - 1));
      else hold(lead, ms);
    }
    previousT = event.t;
    waitedFor = event.step && waitAfterBlock.has(event.step.id) ? waitAfterBlock.get(event.step.id)! : null;
    if (!say) continue;
    if (isHidden(timeline, say.t)) {
      warnings.push(`${say.step} is in a hidden part, so it is not said: ${say.text}`);
      continue;
    }
    const change = event.added ?? timing.steps?.[say.step] ?? {};
    // The words, and the phrases marked in them: the timing file's text can mark its own
    const override = event.added ? undefined : timing.steps?.[say.step]?.text;
    const parsed = override !== undefined ? parseMarks(override) : { text: say.text, marks: (say as Say).marks ?? [] };
    const text = parsed.text;
    const marks: Mark[] = parsed.marks;
    const line = voice.lines[say.step];
    const voiced = line && line.text === text ? line : undefined;
    if (!voiced) warnings.push(`${say.step} has no voice yet (npm run narrate -- ${timeline.name}): ${text}`);
    const durationMs = voiced?.durationMs ?? text.length * ESTIMATED_MS_PER_CHAR;
    const delay = change.delayMs ?? 0;
    const tie = event.added ? undefined : (say as Say).tie;
    const block = tie ? tie.steps.filter((id) => stepIndex.has(id)) : [];
    const eligible = block.filter((id) => {
      const step = timeline.steps[stepIndex.get(id)!];
      return !step.label.startsWith("pause(") && !isHidden(timeline, step.t);
    });
    if (tie && eligible.length === 0) warnings.push(`${say.step} is tied to a block with no visible step, so it is placed like say(): ${text}`);
    let start: number;
    let placedTie: PlacedLine["tie"];
    // An aside over a running replay starts later than its picture (the voice waits, the replay does not): its chapter, if any,
    // shows with the picture
    let holdWasMade = true;
    if (tie && eligible.length > 0) {
      // Where in the sentence each action goes: its marked phrase, or the default place for the first
      const phrases = voiced?.marks?.length === marks.length ? voiced.marks : estimateMarkTimes(text, marks, durationMs);
      const count = Math.max(1, Math.min(marks.length, eligible.length));
      if (marks.length > eligible.length) warnings.push(`${say.step} marks ${marks.length} phrases but its block has ${eligible.length} visible step(s): the last ${marks.length - eligible.length} are not used`);
      const offsets = eligible.slice(0, count).map((id, index) => {
        if (index < marks.length && phrases[index]) {
          const phrase = phrases[index];
          return {
            id,
            offsetMs: phrase.startMs + Math.min(TIE_PHRASE_LEAD_MS, (phrase.endMs - phrase.startMs) / 2),
            anchor: "word" as const,
            word: text.slice(marks[index].from, marks[index].to),
          };
        }
        const anchor = tie.anchor ?? "start";
        if (anchor === "end") return { id, offsetMs: Math.max(0, durationMs - TIE_END_BEFORE_MS), anchor: "end" as const };
        if (typeof anchor === "number") return { id, offsetMs: anchor, anchor: "ms" as const };
        return { id, offsetMs: Math.min(TIE_START_MS, TIE_START_SHARE * durationMs), anchor: "start" as const };
      });
      const placed = placeTie(say, offsets, delay, block.filter((id) => !offsets.some((item) => item.id === id)), previousEnd);
      start = placed.start;
      placedTie = {
        nudgeMs: delay,
        wait: (event.added ? undefined : timing.steps?.[say.step]?.wait) ?? say.wait,
        actions: offsets.map((item, index) => {
          const step = timeline.steps[stepIndex.get(item.id)!];
          const seenOutMs = toOut(placed.seen[index]);
          const targetOutMs = start + item.offsetMs - delay;
          return {
            step: item.id,
            label: step.label,
            seenSrcMs: placed.seen[index],
            seenOutMs,
            targetOutMs,
            offsetMs: item.offsetMs,
            anchor: item.anchor,
            ...(item.word ? { word: item.word } : {}),
            errorMs: seenOutMs - targetOutMs,
          };
        }),
      };
    } else if (say.aside && pageIsMoving(timeline, say.t)) {
      // An aside over a running replay: the replay carries on and the voice waits for the line before, not the other way round
      start = Math.max(toOut(say.t) + delay, previousEnd + NARRATION_GAP_MS, afterHiddenFloor(say.t));
      holdWasMade = false;
    } else {
      // An aside at the very end of a hidden part holds the page the video comes back to after the jump, not before it
      const holdAt = say.aside && (timeline.hidden ?? []).some((part) => part.end === say.t) ? say.t + 1 : say.t;
      hold(holdAt, previousEnd + NARRATION_GAP_MS - (toOut(holdAt) + delay));
      start = toOut(holdAt) + delay;
      // An aside right after a hidden part waits for the page it comes back to, as a tied line does
      if (say.aside) start = Math.max(start, afterHiddenFloor(say.t));
    }
    narration.push({
      step: say.step,
      start,
      durationMs,
      text,
      file: voiced?.file,
      pauses: voiced?.pauses ?? [],
      ...((say as Say).aside ? { aside: true } : {}),
      ...(placedTie ? { tie: placedTie } : {}),
    });
    if (event.added) {
      if (!addedLineStarts.has(event.added.at)) addedLineStarts.set(event.added.at, start);
    } else if (!lineStarts.has(say.t)) {
      const lineStart = say.aside && !holdWasMade ? Math.min(start, toOut(say.t)) : start;
      lineStarts.set(say.t, lineStart);
      if (placedTie || say.aside) newLineStarts.set(say.step, lineStart);
    }
    previousEnd = start + durationMs;
    lastLineTied = Boolean(placedTie);
    lastLineAside = Boolean((say as Say).aside);
    const waits = (event.added ? undefined : timing.steps?.[say.step]?.wait) ?? say.wait;
    if (placedTie) {
      if (waits && block.length > 0) waitAfterBlock.set(block[block.length - 1], previousEnd);
    } else if (waits) waitedFor = previousEnd;
  }
  // The video lasts until the last line has been said
  const end = segments.length ? segments[segments.length - 1].outEnd : 0;
  if (previousEnd + NARRATION_GAP_MS > end) hold(timeline.durationMs, previousEnd + NARRATION_GAP_MS - end);

  const durationMs = segments.length ? segments[segments.length - 1].outEnd : 0;
  const jumps = hidden
    .filter(([start]) => start > 0 && start < timeline.durationMs)
    .map(([start, end]) => ({ outMs: toOut(end), fromSrcMs: start }));
  // The chapters, recorded and added, where they start in the video
  // An added chapter starts with the first line added before its step (not with one of the step ahead, which can be at
  // the same moment); a recorded one with the first line at its moment
  const addedChapters = (timing.chapters ?? []).flatMap((chapter) => {
    const t = stepAnchor(timeline, chapter.at);
    if (t === undefined) warnings.push(`The timing file adds a chapter at a step the recording does not have: ${chapter.at}`);
    return t === undefined ? [] : [{ t: addedLineStarts.get(chapter.at) ?? toOut(t), title: chapter.title }];
  });
  // A chapter starts with its first line when that is a narrate() or an aside and the very first step after the chapter() (whatever
  // happened between them, such as a hidden part, or a millisecond: the step is the chapter's "<title> #1")
  const seenTitles = new Map<string, number>();
  const recordedChapters = (timeline.chapters ?? []).map((chapter) => {
    const count = (seenTitles.get(chapter.title) ?? 0) + 1;
    seenTitles.set(chapter.title, count);
    const firstStep = `${count === 1 ? chapter.title : `${chapter.title} (${count})`} #1`;
    return {
      // Not after the picture held for its first line, which is at the same moment
      t: lineStarts.get(chapter.t) ?? newLineStarts.get(firstStep) ?? toOut(chapter.t),
      title: chapter.title,
    };
  });
  const chapters = [...recordedChapters, ...addedChapters].sort((a, b) => a.t - b.t);

  // Text overlays: recorded (overlay()) with any timing changes, plus overlays added in the timing file
  const overlayKeys = addedOverlayKeys(timing.overlays ?? []);
  const recordedOverlays: PlacedOverlay[] = (timeline.overlays ?? [])
    .filter((item) => !isHidden(timeline, item.t))
    .map((item, index) => {
      const step = item.step ?? `overlay-${index + 1}`;
      const change = item.step ? timing.steps?.[item.step] : undefined;
      const start = Math.max(0, (lineStarts.get(item.t) ?? toOut(item.t)) + (change?.delayMs ?? 0));
      const durationMs = change?.durationMs ?? item.durationMs;
      return {
        step,
        start,
        durationMs,
        text: change?.text ?? item.text,
        title: change?.title !== undefined ? change.title || undefined : item.title,
        position: change?.position ?? item.position ?? "top-right",
      };
    });
  const addedOverlays: PlacedOverlay[] = (timing.overlays ?? []).flatMap((item, index) => {
    const t = stepAnchor(timeline, item.at);
    if (t === undefined) {
      warnings.push(`The timing file adds an overlay at a step the recording does not have: ${item.at}`);
      return [];
    }
    const base = addedLineStarts.get(item.at) ?? toOut(t);
    return [
      {
        step: overlayKeys[index],
        start: Math.max(0, base + (item.delayMs ?? 0)),
        durationMs: item.durationMs ?? 3500,
        text: item.text,
        title: item.title || undefined,
        position: item.position ?? "top-right",
      },
    ];
  });
  const overlays = [...recordedOverlays, ...addedOverlays].sort((a, b) => a.start - b.start);
  // Clips: from where the stretch starts to where it ends. It is a fixed length of the recording kept whole (activeIntervals), so it is
  // as long in the video unless something made it longer or shorter (the lint says so)
  const clips: PlacedClip[] = (timeline.clips ?? [])
    .filter((item) => !isHidden(timeline, item.t))
    .map((item) => ({ ...item, startMs: toOut(item.t), endMs: toOut(item.t + item.durationMs - 1) + 1 }));
  return { segments, durationMs, jumps, narration, chapters, overlays, clips, warnings, toOut, toSrc };
}

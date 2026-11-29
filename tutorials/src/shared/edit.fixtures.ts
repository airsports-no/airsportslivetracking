import type { Voice } from "./timing";
import type { Action, Frame, Say, Step, Timeline } from "./timeline";

// Small hand-made recordings for the edit's tests: times in ms as the recorder writes them. A step's t is after the wait
// for a still page and the camera's lead (so the action runs about 100 ms later), begin is where the step was entered.

export const STILL = { frameEveryMs: 0 };
export const MOVING = { frameEveryMs: 100 };

export type Recorded = {
  durationMs: number;
  // Page changes: frames every `frameEveryMs` between from and to
  runs: { from: number; to: number; frameEveryMs: number }[];
  steps: (Step & { action?: boolean })[];
  says: Say[];
  hidden?: { start: number; end: number }[];
};

export function timelineOf(recorded: Recorded): Timeline {
  const frames: Frame[] = [{ t: 0, file: "f0.jpg" }];
  for (const run of recorded.runs) {
    for (let t = run.from; t <= run.to; t += run.frameEveryMs || run.to - run.from + 1) frames.push({ t, file: `f${frames.length}.jpg` });
  }
  frames.sort((a, b) => a.t - b.t);
  const actions: Action[] = recorded.steps
    .filter((step) => step.action)
    .map((step) => ({ t: step.t + 100, kind: "click", x: 100, y: 100, box: { x: 90, y: 90, width: 40, height: 20 } }));
  return {
    name: "fixture",
    title: "Fixture",
    viewport: { width: 1920, height: 1080 },
    durationMs: recorded.durationMs,
    frames,
    actions,
    highlights: [],
    overlays: [],
    steps: recorded.steps.map(({ action: _action, ...step }) => step),
    says: recorded.says,
    camera: [],
    holds: [],
    chapters: [],
    hidden: recorded.hidden ?? [],
    edit: {},
    captions: true,
  };
}

// A voice of the given lengths for the lines (by step id)
export const voiceOf = (lengths: Record<string, number>, marks: Record<string, { startMs: number; endMs: number }[]> = {}): Voice => ({
  lines: Object.fromEntries(
    Object.entries(lengths).map(([step, durationMs]) => [
      step,
      { text: `text of ${step}`, file: `${step}.wav`, durationMs, pauses: [], ...(marks[step] ? { marks: marks[step] } : {}) },
    ]),
  ),
});

// With the texts the recording has, so the voice matches them
export function voiceFor(timeline: Timeline, lengths: Record<string, number>, marks: Record<string, { startMs: number; endMs: number }[]> = {}): Voice {
  const voice = voiceOf(lengths, marks);
  for (const say of timeline.says) if (voice.lines[say.step]) voice.lines[say.step].text = say.text;
  return voice;
}

// An untied recording: two lines (one waited for, one not), clicks on a still page and a click on a running replay
export function untiedRecording(): Recorded {
  return {
    durationMs: 30000,
    runs: [
      { from: 0, to: 500, frameEveryMs: 100 },
      { from: 3200, to: 3500, frameEveryMs: 100 },
      { from: 9000, to: 20000, frameEveryMs: 100 },
    ],
    steps: [
      { id: "A #1", t: 1000, label: 'say("First")' },
      { id: "A #2", t: 3000, label: "click one", action: true },
      { id: "A #3", t: 6000, label: 'say("Second")' },
      { id: "A #4", t: 14000, label: "click two", action: true },
      { id: "A #5", t: 24000, label: 'say("Third")' },
    ],
    says: [
      { t: 1000, step: "A #1", text: "First", wait: false },
      { t: 6000, step: "A #3", text: "Second", wait: true },
      { t: 24000, step: "A #5", text: "Third", wait: true },
    ],
  };
}

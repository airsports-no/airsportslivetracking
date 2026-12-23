import { AFTER_HIDDEN_LINE_MS, NARRATION_GAP_MS, pageIsMoving, stepSeenMoment, TIE_TOLERANCE_MS, type Edit, type PlacedLine } from "./edit";
import { INTRO_MS, TRANSITION_MS } from "./layout";
import { isHidden, type Timeline } from "./timeline";

// Warnings from the computed edit, before anyone listens: where a narration line and the action it talks about are not in
// step, so that the script can be corrected from the numbers. They are warnings, not failures.

export type LintKind =
  | "no-action"
  | "tie-offset"
  | "talks-over"
  | "frozen-replay"
  | "two-actions"
  | "before-page"
  | "nudged-tie"
  | "clip-length"
  | "clip-overrun";

export type LintFinding = {
  kind: LintKind;
  // The line's step, the script line it is at (when recorded), and the video time in ms (as the MP4's clock shows it)
  step: string;
  scriptLine?: number;
  videoMs: number;
  message: string;
  advice: string;
};

// The time in the finished video: the title card comes first
// A clip may differ this much from the length it was asked to have
const CLIP_LENGTH_TOLERANCE_MS = 300;

export const VIDEO_OFFSET_MS = INTRO_MS - TRANSITION_MS;

const clock = (ms: number) => {
  const tenths = Math.round(ms / 100);
  return `${Math.floor(tenths / 600)}:${String(Math.floor(tenths / 10) % 60).padStart(2, "0")}.${tenths % 10}`;
};
export const videoClock = (editMs: number) => clock(VIDEO_OFFSET_MS + editMs);
const seconds = (ms: number) => `${(Math.abs(ms) / 1000).toFixed(1)} s`;

export function lintEdit(timeline: Timeline, edit: Edit): LintFinding[] {
  const findings: LintFinding[] = [];
  const says = new Map(timeline.says.map((say) => [say.step, say]));
  const stepIndex = new Map(timeline.steps.map((step, index) => [step.id, index]));
  const lineOf = (id: string) => timeline.steps[stepIndex.get(id) ?? -1]?.line;
  const lines = edit.narration.filter((line) => says.has(line.step));
  const add = (line: PlacedLine, kind: LintKind, videoEditMs: number, message: string, advice: string) =>
    findings.push({ kind, step: line.step, scriptLine: lineOf(line.step), videoMs: VIDEO_OFFSET_MS + videoEditMs, message, advice });

  // Which line each step belongs to: the steps of a narrate() block belong to it, and the steps after a say() to that say()
  // (until the next line); a step after a narrate() block, outside it, belongs to no line
  const owner = new Map<string, string>();
  let current: string | undefined;
  for (const step of timeline.steps) {
    if (says.has(step.id)) current = step.id;
    else if (current) {
      const tie = says.get(current)!.tie;
      owner.set(step.id, tie ? (tie.steps.includes(step.id) ? current : "(none)") : current);
    }
  }
  // The steps that are an action on the screen, and where each is seen in the video
  const actionSteps = timeline.steps.flatMap((step, index) =>
    says.has(step.id) || step.label.startsWith("pause(") || isHidden(timeline, step.t)
      ? []
      : [{ step, seenOut: edit.toOut(stepSeenMoment(timeline, index)), clicks: timeline.actions.some((item) => Math.abs(item.t - stepSeenMoment(timeline, index)) < 5) }],
  );
  const end = (line: PlacedLine) => line.start + line.durationMs;

  for (const line of lines) {
    const say = says.get(line.step)!;
    const mine = actionSteps.filter((item) => owner.get(item.step.id) === line.step);
    const tied = Boolean(line.tie);
    // A line that overlaps no action and is not said to be an aside
    if (!tied && !say.aside) {
      const overlapping = actionSteps.filter((item) => item.seenOut >= line.start - 300 && item.seenOut <= end(line) + 300);
      if (overlapping.length === 0) {
        add(
          line,
          "no-action",
          line.start,
          `"${line.text.slice(0, 60)}" overlaps no action on the screen`,
          "if it is not about an action, say so: say(text, { aside: true }); if it is, put the steps in narrate(text, async () => { ... })",
        );
      }
    }
    // Two actions in one sentence that is not tied
    if (!tied && !say.aside) {
      const during = mine.filter((item) => item.clicks && item.seenOut >= line.start && item.seenOut <= end(line) + 500);
      if (during.length >= 2) {
        add(
          line,
          "two-actions",
          line.start,
          `"${line.text.slice(0, 60)}" is one untied sentence over ${during.length} actions (${during.map((item) => item.step.id).join(", ")})`,
          "use narrate(text, async () => { ... }) with a {marked phrase} for each action, or split the sentence in two",
        );
      }
    }
    // A tied action seen away from where its sentence says it
    for (const action of line.tie?.actions ?? []) {
      if (Math.abs(action.errorMs) > TIE_TOLERANCE_MS) {
        add(
          line,
          "tie-offset",
          action.seenOutMs,
          `${action.step} (${action.label.slice(0, 50)}) is seen ${seconds(action.errorMs)} ${action.errorMs > 0 ? "after" : "before"} where "${line.text.slice(0, 40)}..." says it (tolerance ${seconds(TIE_TOLERANCE_MS)})`,
          "the edit could not move it that far (a page that is moving can only be slowed or sped up by so much): put a say(..., { aside: true }) or a pause() before it, or a shorter sentence",
        );
      }
    }
    if (line.tie && line.tie.nudgeMs !== 0) {
      add(
        line,
        "nudged-tie",
        line.start,
        `the timing file's delayMs (${line.tie.nudgeMs} ms) shifts this tied line against its action`,
        "remove delayMs from the timing file unless the shift is deliberate: the edit already places the line from its action",
      );
    }
    // A line that starts before the new page has faded in after a hidden part
    const part = (timeline.hidden ?? []).find((item) => item.start > 0 && say.t >= item.end - 1 && say.t - item.end <= 800);
    if (part) {
      const pageAt = edit.toOut(part.end) + AFTER_HIDDEN_LINE_MS;
      if (line.start < pageAt - 50) {
        add(
          line,
          "before-page",
          line.start,
          `"${line.text.slice(0, 50)}" starts ${seconds(pageAt - line.start)} before the page it comes back to has faded in`,
          "tie it with narrate(), which waits for the page, or delay it with delayMs about 800",
        );
      }
    }
  }

  // An action seen while another line plays: the next thing begins before the line has ended
  for (const line of lines) {
    for (const item of actionSteps) {
      const ownerId = owner.get(item.step.id);
      if (ownerId === line.step || !ownerId) continue;
      if (item.seenOut >= line.start + 200 && item.seenOut <= end(line) - 300) {
        const next = edit.narration.find((candidate) => candidate.step === ownerId);
        add(
          line,
          "talks-over",
          item.seenOut,
          `"${line.text.slice(0, 50)}" is still being said (until ${videoClock(end(line))}) when ${item.step.id} (${item.step.label.slice(0, 45)}) is seen, which ${next ? `belongs to the line "${next.text.slice(0, 40)}"` : "belongs to no line"}`,
          "tie that line to its steps with narrate(), or let this line be waited for (say(text) or narrate(text, block) without wait: false)",
        );
      }
    }
  }

  // The video jumps over a hidden part to another page while a line is still being said
  for (const jump of edit.jumps) {
    for (const line of lines) {
      if (jump.outMs > line.start + 200 && jump.outMs < end(line) - 300) {
        add(
          line,
          "talks-over",
          jump.outMs,
          `"${line.text.slice(0, 50)}" is still being said (until ${videoClock(end(line))}) when the video jumps over a hidden part to another page`,
          "tie the line to its steps with narrate(), or put pause(ms) before startHidden() for as long as the line needs",
        );
      }
    }
  }

  // A line held over a moving page: the replay stands still while it speaks
  for (const segment of edit.segments) {
    if (segment.holdAt === undefined || segment.outEnd - segment.outStart < 600 || isHidden(timeline, segment.holdAt) || segment.holdAt >= timeline.durationMs - 1) continue;
    if (!pageIsMoving(timeline, segment.holdAt)) continue;
    const line = lines.find((item) => segment.outStart >= item.start - 50 && segment.outStart <= end(item) + NARRATION_GAP_MS);
    if (!line) continue;
    add(
      line,
      "frozen-replay",
      segment.outStart,
      `the picture is held still for ${seconds(segment.outEnd - segment.outStart)} over a page that is moving (a running replay) while "${line.text.slice(0, 50)}" is said`,
      `the replay has no footage to fill that time: say the line as say(text, { wait: false, aside: true }) and follow it with pause(${Math.ceil((segment.outEnd - segment.outStart) / 500) * 500}) (about as long as the picture was held), so the replay plays while it is said`,
    );
  }
  // A clip (showClip) is a fixed stretch: it is as long in the video as it was asked to be, and the lines said over it end with it
  for (const clip of edit.clips) {
    const length = clip.endMs - clip.startMs;
    if (Math.abs(length - clip.durationMs) > CLIP_LENGTH_TOLERANCE_MS) {
      const line = lines.find((item) => item.start >= clip.startMs - 50 && item.start <= clip.endMs) ?? lines[0];
      if (line) {
        add(
          line,
          "clip-length",
          clip.startMs,
          `${clip.step} (${clip.file}) lasts ${seconds(length)} in the video but was asked to last ${seconds(clip.durationMs)}: a line said over it was waited for, so the footage stood still or the picture was held`,
          "make `seconds` longer than the lines said over it need, or let them be asides at moments of the clip (says: [{ at, text }])",
        );
      }
    }
    for (const line of lines) {
      if (line.start >= clip.startMs - 50 && line.start < clip.endMs && end(line) > clip.endMs + CLIP_LENGTH_TOLERANCE_MS) {
        add(
          line,
          "clip-overrun",
          line.start,
          `"${line.text.slice(0, 50)}" is said from ${videoClock(line.start)} over ${clip.file} and is still being said ${seconds(end(line) - clip.endMs)} after the clip has ended`,
          "start the line earlier in the clip (its `at`), shorten it, or make the clip longer",
        );
      }
    }
  }
  const seen = new Set<string>();
  return findings
    .sort((a, b) => a.videoMs - b.videoMs)
    .filter((finding) => {
      const key = `${finding.kind}|${finding.step}|${Math.round(finding.videoMs / 500)}`;
      return seen.has(key) ? false : (seen.add(key), true);
    });
}

// The warnings as printed: the script line, the video time, what is wrong and what to do
export function formatLint(name: string, findings: LintFinding[]): string[] {
  return findings.map(
    (finding) =>
      `  scripts/${name}.ts${finding.scriptLine ? `:${finding.scriptLine}` : ""}  at ${clock(finding.videoMs)}  [${finding.kind}] ${finding.message}\n      To fix: ${finding.advice}`,
  );
}

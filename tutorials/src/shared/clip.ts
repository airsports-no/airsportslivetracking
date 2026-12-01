import { tapProblems, type Tap } from "./ad";
import type { Clip } from "./timeline";

// showClip(): a video file from public/media/ shown in a tutorial for a fixed stretch. The pure parts: what the file and the options
// make of it (validated like an advertisement's video scene, whose taps and phone frame this reuses), where the phone sits in the frame,
// and what is on screen at a moment of the video.

export const CLIP_FADE_MS = 250;

// A line said at a moment of the clip: `at` seconds into the stretch
export type ClipCue = { at: number; text: string; spoken?: string };

export type ClipOptions = {
  // Where in the file the stretch starts (seconds, 0 by default)
  from?: number;
  // How long it is in the video (seconds): to the end of the file by default. Longer than the file allows is an error
  seconds?: number;
  frame?: "phone";
  // The touches, in seconds of the FILE: by default those of the file's own `<name>.taps.json` beside it
  taps?: Tap[];
  // Lines said at moments of the clip (asides, not waited for): `at` is seconds into the stretch
  says?: ClipCue[];
};

// What the file is like: its picture's size and length, and its own taps
export type ClipSource = { width: number; height: number; seconds: number; taps?: Tap[] };

export type ResolvedClip = {
  clip: Omit<Clip, "t" | "step">;
  // The lines at their moments, in order
  cues: ClipCue[];
  errors: string[];
  warnings: string[];
};

export function resolveClip(file: string, options: ClipOptions, source: ClipSource): ResolvedClip {
  const errors: string[] = [];
  const warnings: string[] = [];
  const from = options.from ?? 0;
  if (!(source.width > 0 && source.height > 0 && source.seconds > 0)) errors.push(`${file}: no picture (${source.width}x${source.height}, ${source.seconds} s)`);
  if (from < 0 || from >= source.seconds) errors.push(`${file}: from ${from} s is outside the file (${source.seconds.toFixed(2)} s)`);
  const seconds = options.seconds ?? source.seconds - from;
  if (!(seconds > 0)) errors.push(`${file}: seconds must be above 0`);
  // The stretch plays at normal speed, and a fade out plays the clip's tail: it needs the footage
  if (seconds > source.seconds - from + 0.05) {
    errors.push(`${file}: ${seconds} s from ${from} s needs ${(from + seconds).toFixed(2)} s of footage, and the file is ${source.seconds.toFixed(2)} s long`);
  }
  if (options.frame === "phone" && source.width > source.height) warnings.push(`${file} is framed as a phone but is a landscape picture (${source.width}x${source.height})`);
  const taps = options.taps ?? source.taps;
  const problems = tapProblems(taps, from, 1, seconds);
  errors.push(...problems.errors.map((error) => `${file}: ${error}`));
  warnings.push(...problems.warnings.map((warning) => `${file}: ${warning}`));
  const cues = [...(options.says ?? [])].sort((a, b) => a.at - b.at);
  for (const cue of cues) {
    if (!cue.text.trim()) errors.push(`${file}: a line at ${cue.at} s has no text`);
    if (!(cue.at >= 0 && cue.at < seconds)) errors.push(`${file}: the line at ${cue.at} s is outside the stretch (0 to ${seconds} s)`);
  }
  return {
    clip: { file, from, durationMs: Math.round(seconds * 1000), ...(options.frame ? { frame: options.frame } : {}), width: source.width, height: source.height, ...(taps?.length ? { taps } : {}) },
    cues,
    errors,
    warnings,
  };
}

// The taps file a recorded or cut phone clip has beside it: { taps: [{ t, x, y }] } (extra fields such as a label are ignored)
export function parseTapsFile(text: string): Tap[] {
  const parsed = JSON.parse(text) as { taps?: { t: number; x: number; y: number }[] };
  return (parsed.taps ?? []).map(({ t, x, y }) => ({ t, x, y }));
}

// The phone, or the picture, in the area it is shown in: the largest that fits, in the middle. A phone's screen keeps the file's proportions.
export function clipBox(clip: Pick<Clip, "width" | "height">, area: { width: number; height: number }) {
  const aspect = clip.width / clip.height;
  const h = Math.min(area.height, area.width / aspect);
  const w = h * aspect;
  return { x: (area.width - w) / 2, y: (area.height - h) / 2, w, h };
}

// A phone clip in a tutorial: the phone as tall as the frame allows (below the header, with a margin that leaves room for the bezel and
// its shadow) and on the right, and the left for the narration line, large, the way the advertisements' wide layout does it. The text box
// is where that line is set. Pure, and tested.
export function phoneClipLayout(
  clip: Pick<Clip, "width" | "height">,
  frame: { width: number; height: number; headerHeight: number },
) {
  const aspect = clip.width / clip.height;
  const margin = 34; // clear of the frame's edge and of the header: bezel (about 18 px) and shadow stay inside the picture
  const bezel = 20;
  const h = Math.round(frame.height - frame.headerHeight - 2 * (margin + bezel));
  const w = Math.round(h * aspect);
  const centre = Math.round(frame.width * 0.72);
  const x = Math.min(frame.width - margin - bezel - w, centre - Math.round(w / 2));
  const y = frame.headerHeight + margin + bezel;
  const left = 150;
  const textRight = x - bezel - 90;
  return { screen: { x, y, w, h }, text: { left, top: y, width: Math.max(300, textRight - left), height: h } };
}

// A clip where it is in the video: from startMs to endMs (video time, from the edit)
export type PlacedClip = Clip & { startMs: number; endMs: number };

// What is on screen at a moment of the video: whether the clip shows, how opaque it is (it fades in and out), and the second of the
// file it is at (the stretch plays at normal speed from its start)
export function clipAt(clip: PlacedClip, outMs: number) {
  const local = outMs - clip.startMs;
  const length = clip.endMs - clip.startMs;
  const visible = local >= 0 && local <= length;
  const opacity = visible ? Math.max(0, Math.min(1, local / CLIP_FADE_MS, (length - local) / CLIP_FADE_MS)) : 0;
  return { visible, opacity, mediaSeconds: clip.from + Math.min(Math.max(0, local), clip.durationMs) / 1000 };
}

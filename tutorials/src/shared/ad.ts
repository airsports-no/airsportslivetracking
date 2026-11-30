import { computeEdit, stepAnchor, type Edit } from "./edit";
import { brand } from "../remotion/brand";
import type { Timeline } from "./timeline";

// Advertisements: short music-led videos (15 to 30 s) for social media, made from the recordings (npm run record) of
// scripts, in three shapes from one definition in ads/<name>.ts. Pure code shared by the render command, the
// compositions and `npm run ad -- <name> --check`.

export type AdShape = "vertical" | "square" | "wide";
export const AD_SHAPES: AdShape[] = ["vertical", "square", "wide"];
export const AD_FPS = 30;
export const AD_SIZES: Record<AdShape, { width: number; height: number }> = {
  vertical: { width: 1080, height: 1920 },
  square: { width: 1080, height: 1080 },
  wide: { width: 1920, height: 1080 },
};
export const AD_WARN_SECONDS = 30;
// Shorter scenes are mistakes (a stretch that resolved to nothing)
export const AD_MIN_SCENE_MS = 400;
export const AD_DEFAULT_TRANSITION_MS = 280;
export const adCompositionId = (name: string, shape: AdShape) => `Ad-${name.replace(/[^a-zA-Z0-9-]/g, "-")}-${shape}`;

// A part of the recording's page to frame, as fractions of the page (0 to 1 from its top left), or in the page's CSS
// pixels with px: true. The frame is the smallest area of the shape's proportions that contains it: a wider rectangle
// than the shape gets more height, so it is never cropped; one larger than the page ends as the page's middle (cover).
export type Focus = { x: number; y: number; width: number; height: number; px?: boolean };
// Two focuses: a slow move from the first to the second over the scene (push-in or pan), eased at both ends
export type FocusMove = Focus | [Focus, Focus];

// side: keep the text to one half of the frame ("right": over the right half, for a picture whose subject is on the left)
export type ClipText = string | { text: string; position?: "top" | "bottom"; side?: "left" | "right" };

export type TextScene = {
  kind: "text";
  // One or two short lines
  lines: string[];
  // A smaller line below
  sub?: string;
  // The last line in the brand's red
  accent?: boolean;
  seconds?: number;
  transition?: "fade" | "cut";
};

export type ClipScene = {
  kind: "clip";
  // The recording (scripts/<recording>.ts, recorded with npm run record)
  recording: string;
  // Another recording in some shapes: a phone-page recording for vertical, the wide one for wide. Its chapters or steps
  // are found by the same names (`at: { seconds }` is in each recording's own time)
  recordingFor?: Partial<Record<AdShape, string>>;
  // Which stretch: a chapter by its title (up to the next chapter), steps `[from, to]` named as in the timing file
  // (`npm run steps -- <recording>`: from where the camera starts moving to `from` up to `to`, or the end), or
  // `seconds: [start, end]` in the recording's own time. None: all of it. Dead time is cut as in the tutorial.
  at?: { chapter: string } | { steps: [string, string?] } | { seconds: [number, number] };
  // Playback speed of the stretch (2: twice as fast)
  speed?: number;
  // Seconds in the ad: the stretch's length divided by speed by default; shorter cuts it, longer holds its last picture
  seconds?: number;
  text?: ClipText;
  // Another placement of the text in some shapes ({ text, position: "top", side: "right" })
  textFor?: Partial<Record<AdShape, ClipText>>;
  // How the page is framed in each shape. Without: the whole page, which in vertical and square is a crop of its middle
  focus?: Partial<Record<AdShape, FocusMove>>;
  // The drawn cursor and click ripples (on by default)
  cursor?: boolean;
  // The recording's highlights (dimmed page around an element): on by default
  highlights?: boolean;
  transition?: "fade" | "cut";
};

// A video file from elsewhere (generated footage, a phone recording): public/media/<file>, a stretch of it, framed per shape
// like a clip. Muted unless `audio` is given: the ad's music is the sound.
// A touch shown on a phone recording: when (seconds of the FILE, so it stays right whatever `from` and `speed` are) and where
// (fractions of the picture, 0 to 1 from its top left)
export type Tap = { t: number; x: number; y: number };

export type VideoScene = {
  kind: "video";
  // The file in public/media/ (committed to git: an ad cannot be rendered without its source clips, so keep them small)
  file: string;
  // Where in the file it starts (seconds, 0 by default)
  from?: number;
  // Playback speed (0.5: slow motion)
  speed?: number;
  // Seconds in the ad: the stretch from `from` to the end of the file divided by speed by default. Longer than the file
  // allows is an error (the clip would freeze)
  seconds?: number;
  text?: ClipText;
  // Another placement of the text in some shapes ({ text, position: "top", side: "left" }): keeps it off the part of the picture that matters
  textFor?: Partial<Record<AdShape, ClipText>>;
  // How the picture is framed in each shape (fractions of the video's picture, or px of it). Without: the whole picture
  // covers the frame, cropped in the middle
  focus?: Partial<Record<AdShape, FocusMove>>;
  // "phone": a portrait recording of a phone screen shown as a phone (rounded screen, thin bezel, soft shadow) on the
  // brand's background, with the text above it (vertical, square) or beside it (wide)
  frame?: "phone";
  // Keep the clip's own sound under the music: true (half level) or a volume between 0 and 1. Muted by default
  audio?: boolean | number;
  // The touches of the pilot's finger in the recording (a record-app clip writes them to <clip>.taps.json), drawn as a ring that closes
  // in on the spot and a ripple at the moment of the tap, in every shape. Keep each tapped stretch on screen for about 0.8 s before
  // the tap and 0.4 s after (`--check` warns)
  taps?: Tap[];
  // Another file, start, speed or framing in some shapes (a vertical and a wide version of the same shot)
  override?: Partial<Record<AdShape, Partial<Pick<VideoScene, "file" | "from" | "speed" | "frame" | "focus" | "taps">>>>;
  transition?: "fade" | "cut";
};

export type EndScene = {
  kind: "end";
  // The closing line
  line: string;
  // The small line under it. Every ad points to airsports: without this it is the web address of brand.site
  // (airsports.no); give a text to say something else (a campaign page, "airsports.no/tutorials")
  sub?: string;
  seconds?: number;
  transition?: "fade" | "cut";
};

export type AdScene = TextScene | ClipScene | VideoScene | EndScene;

export type Ad = {
  scenes: AdScene[];
  // Background music: the brand's track by default (brand.music), false for none, or a file in public/
  music?: false | string;
  // Length of the cross-fade into a scene whose transition is "fade" (the default), ms
  transitionMs?: number;
};

export const defineAd = (ad: Ad) => ad;

// The small line of a closing card: the ad's own, else the brand's web address
export const endSub = (scene: EndScene) => scene.sub ?? brand.site;

// The recordings a clip uses in a shape
export const clipRecording = (scene: ClipScene, shape: AdShape) => scene.recordingFor?.[shape] ?? scene.recording;
export const adRecordings = (ad: Ad) => [
  ...new Set(ad.scenes.flatMap((scene) => (scene.kind === "clip" ? [scene.recording, ...Object.values(scene.recordingFor ?? {})] : []))),
];

// The video scene as it is in a shape: its own fields with the shape's override on top
export const videoFor = (scene: VideoScene, shape: AdShape) => ({ ...scene, ...(scene.override?.[shape] ?? {}) });

// ---- taps ------------------------------------------------------------------------------------------------------

// A ring closes in on the spot for TAP_LEAD_MS, then a ripple spreads and fades for TAP_TAIL_MS
export const TAP_LEAD_MS = 550;
export const TAP_TAIL_MS = 550;
// What a viewer needs on screen to see what was tapped: before the tap, and after it
export const TAP_MIN_BEFORE_S = 0.8;
export const TAP_MIN_AFTER_S = 0.4;
export type TapMark = { x: number; y: number; phase: "approach" | "ripple"; progress: number };

// The marks to draw at a moment of the file (seconds): none outside every tap's lead and tail
export function tapMarks(taps: Tap[] | undefined, sourceSeconds: number): TapMark[] {
  const marks: TapMark[] = [];
  for (const tap of taps ?? []) {
    const ms = (sourceSeconds - tap.t) * 1000;
    if (ms >= -TAP_LEAD_MS && ms < 0) marks.push({ x: tap.x, y: tap.y, phase: "approach", progress: (ms + TAP_LEAD_MS) / TAP_LEAD_MS });
    else if (ms >= 0 && ms <= TAP_TAIL_MS) marks.push({ x: tap.x, y: tap.y, phase: "ripple", progress: ms / TAP_TAIL_MS });
  }
  return marks;
}

// Where a mark is in the frame the picture is shown in (px of that frame), given the window of the picture that is shown
export function tapPosition(tap: { x: number; y: number }, picture: { width: number; height: number }, window: Window, boxWidth: number) {
  const scale = boxWidth / window.width;
  return { x: (tap.x * picture.width - (window.cx - window.width / 2)) * scale, y: (tap.y * picture.height - (window.cy - window.height / 2)) * scale };
}

// What is wrong with a scene's taps: out of the picture, or too little of the stretch before or after to read what is tapped.
// Taps outside the stretch shown are not drawn and not judged.
export function tapProblems(taps: Tap[] | undefined, from: number, speed: number, seconds: number): { errors: string[]; warnings: string[] } {
  const errors: string[] = [];
  const warnings: string[] = [];
  for (const tap of taps ?? []) {
    if (!(tap.x >= 0 && tap.x <= 1 && tap.y >= 0 && tap.y <= 1)) {
      errors.push(`tap at ${tap.t} s has x ${tap.x}, y ${tap.y}: they are fractions of the picture (0 to 1)`);
      continue;
    }
    const at = (tap.t - from) / speed;
    if (at < 0 || at > seconds) continue;
    if (at < TAP_MIN_BEFORE_S) warnings.push(`the tap at ${tap.t} s comes ${at.toFixed(2)} s into the scene: less than ${TAP_MIN_BEFORE_S} s to see what is tapped`);
    if (seconds - at < TAP_MIN_AFTER_S) warnings.push(`the tap at ${tap.t} s has ${(seconds - at).toFixed(2)} s of the scene after it: less than ${TAP_MIN_AFTER_S} s`);
  }
  return { errors, warnings };
}

export const adMediaFiles = (ad: Ad) => [
  ...new Set(
    ad.scenes.flatMap((scene) =>
      scene.kind === "video" ? [scene.file, ...Object.values(scene.override ?? {}).flatMap((item) => (item?.file ? [item.file] : []))] : [],
    ),
  ),
];
export const MEDIA_DIR = "media";
// What a video file is like (read with ffprobe by the command, from the file in the browser by the composition)
export type MediaInfo = { width: number; height: number; seconds: number; hasAudio?: boolean };
export const phoneVolume = (audio: VideoScene["audio"]) => (audio === true ? 0.5 : typeof audio === "number" ? Math.min(1, Math.max(0, audio)) : 0);

export const DEFAULT_SECONDS = { text: 2.4, end: 3.2 };

// ---- layout per shape ------------------------------------------------------------------------------------------

// Safe areas, in pixels of the shape. Vertical video loses its top 14% and bottom 20% to the apps' own interface (title,
// account and buttons above; caption, music line and navigation below), so text and the logo stay between y = 269 and
// 1536; the sides keep 72 px. Square keeps 72 px all round, wide 72 px above and below and 96 px at the sides.
export type AdLayout = {
  width: number;
  height: number;
  safe: { top: number; bottom: number; left: number; right: number };
  // Font sizes (px): a line on a text card, the text over a clip and on the closing card, a small line
  hook: number;
  line: number;
  sub: number;
  wordmarkHeight: number;
};

export const adLayout = (shape: AdShape): AdLayout => {
  const { width, height } = AD_SIZES[shape];
  if (shape === "vertical") {
    return {
      width,
      height,
      safe: { top: Math.round(height * 0.14), bottom: Math.round(height * 0.2), left: 72, right: 72 },
      hook: 124,
      line: 92,
      sub: 46,
      wordmarkHeight: 120,
    };
  }
  if (shape === "square") {
    return { width, height, safe: { top: 72, bottom: 72, left: 72, right: 72 }, hook: 112, line: 84, sub: 42, wordmarkHeight: 104 };
  }
  return { width, height, safe: { top: 72, bottom: 72, left: 96, right: 96 }, hook: 140, line: 92, sub: 46, wordmarkHeight: 120 };
};

// Roughly how many characters of Inter bold fit on a line of the safe width at that font size
export const charsPerLine = (layout: AdLayout, fontSize: number) =>
  Math.floor((layout.width - layout.safe.left - layout.safe.right) / (fontSize * 0.6));

// ---- resolving ------------------------------------------------------------------------------------------------

// The recording's edit for an advertisement: dead time cut and click holds kept, but no narration (an ad has no
// captions, and the tutorial's lines and timing file do not apply)
export const adEdit = (timeline: Timeline): Edit => computeEdit({ ...timeline, says: [] }, { lines: {} }, {});

export type ResolvedClip = {
  // The stretch in the recording's edit time (after the cuts, ms): played from startMs at `speed`
  startMs: number;
  endMs: number;
  speed: number;
};

export type ResolvedScene = {
  scene: AdScene;
  index: number;
  // How long the scene is in the finished ad (ms): a fade into it counts as the end of the scene before
  durationMs: number;
  transition: "fade" | "cut";
  clip?: ResolvedClip;
  video?: { file: string; from: number; speed: number };
};

// Frames: a scene lasts its own length; a fade into it adds the fade's length to it, which it overlaps with the scene
// before, so the ad is as long as its scenes together
export const sceneFrames = (item: ResolvedScene, fps: number) => Math.max(1, Math.round((item.durationMs / 1000) * fps));
export const transitionFrames = (resolved: ResolvedAd, fps: number) => Math.max(1, Math.round((resolved.transitionMs / 1000) * fps));
export const adFrames = (resolved: ResolvedAd, fps: number) => resolved.scenes.reduce((sum, item) => sum + sceneFrames(item, fps), 0);

export type ResolvedAd = {
  scenes: ResolvedScene[];
  transitionMs: number;
  totalMs: number;
  errors: string[];
  warnings: string[];
};

const similar = (wanted: string, options: string[]) => {
  const lower = wanted.toLowerCase();
  return options.filter((option) => option.toLowerCase().includes(lower) || lower.includes(option.toLowerCase())).slice(0, 6);
};

// The stretch in the recording's own time (ms), or what is wrong with how it is named
function resolveStretch(clip: ClipScene, recording: string, timeline: Timeline): { start: number; end: number } | string {
  const at = clip.at;
  if (!at) return { start: 0, end: timeline.durationMs };
  if ("chapter" in at) {
    const chapters = timeline.chapters ?? [];
    const index = chapters.findIndex((chapter) => chapter.title.toLowerCase() === at.chapter.toLowerCase());
    if (index < 0) {
      const titles = chapters.map((chapter) => `"${chapter.title}"`).join(", ");
      return `${recording} has no chapter "${at.chapter}" (it has: ${titles || "none: add chapter() to its script"})`;
    }
    return { start: chapters[index].t, end: chapters[index + 1]?.t ?? timeline.durationMs };
  }
  if ("steps" in at) {
    const [from, to] = at.steps;
    const ids = timeline.steps.map((step) => step.id);
    for (const id of [from, to]) {
      if (id && !ids.includes(id)) {
        const near = similar(id, ids);
        return `${recording} has no step "${id}"${near.length ? ` (did you mean ${near.join(", ")}?)` : ""}: npm run steps -- ${recording}`;
      }
    }
    return { start: stepAnchor(timeline, from)!, end: to ? stepAnchor(timeline, to)! : timeline.durationMs };
  }
  const [start, end] = at.seconds;
  if (!(end > start) || start < 0) return `seconds: [${start}, ${end}] is not a stretch`;
  if (start * 1000 >= timeline.durationMs) {
    return `seconds: [${start}, ${end}] starts after the end of ${recording} (${(timeline.durationMs / 1000).toFixed(1)} s)`;
  }
  return { start: start * 1000, end: Math.min(end * 1000, timeline.durationMs) };
}

// Works out every scene's length and stretch. timelines: the recordings the clips name (missing ones are errors);
// edits: a cache of their edits, filled in here
export function resolveAd(
  ad: Ad,
  timelines: Record<string, Timeline | undefined>,
  shape: AdShape,
  edits = new Map<string, Edit>(),
  media: Record<string, MediaInfo | undefined> = {},
): ResolvedAd {
  const errors: string[] = [];
  const warnings: string[] = [];
  const transitionMs = ad.transitionMs ?? AD_DEFAULT_TRANSITION_MS;
  const editOf = (name: string, timeline: Timeline) => {
    let edit = edits.get(name);
    if (!edit) {
      edit = adEdit(timeline);
      edits.set(name, edit);
    }
    return edit;
  };
  if (ad.scenes.length === 0) errors.push("The ad has no scenes");
  if (!ad.scenes.some((scene) => scene.kind === "end")) {
    warnings.push(`The ad has no closing ("end") scene, so nothing in it points to ${brand.site}: add { kind: "end", line: "..." }`);
  } else if (ad.scenes[ad.scenes.length - 1].kind !== "end") {
    warnings.push(`The closing ("end") scene is not the last: the ad should end on the card that points to ${brand.site}`);
  }
  const scenes = ad.scenes.map((scene, index): ResolvedScene => {
    const where = `Scene ${index + 1} (${scene.kind})`;
    const transition = index === 0 ? "cut" : (scene.transition ?? "fade");
    let durationMs = 0;
    let clip: ResolvedClip | undefined;
    let video: ResolvedScene["video"];
    if (scene.kind === "video") {
      const mine = videoFor(scene, shape);
      const info = media[mine.file];
      const from = mine.from ?? 0;
      const speed = mine.speed ?? 1;
      video = { file: mine.file, from, speed };
      if (!(speed > 0)) errors.push(`${where}: speed must be above 0`);
      if (!info) {
        errors.push(`${where}: there is no video file public/${MEDIA_DIR}/${mine.file}`);
      } else {
        // A fade into the scene is part of its picture (it plays under the fade): it needs footage too
        const fadeMs = index > 0 && transition === "fade" ? transitionMs : 0;
        const available = (info.seconds - from) / speed - fadeMs / 1000;
        if (from < 0 || from >= info.seconds) errors.push(`${where}: from ${from} s is outside ${mine.file} (${info.seconds.toFixed(2)} s)`);
        durationMs = (scene.seconds ?? Math.max(0, available)) * 1000;
        const problems = tapProblems(mine.taps, from, speed, durationMs / 1000);
        errors.push(...problems.errors.map((error) => `${where}: ${error}`));
        warnings.push(...problems.warnings.map((warning) => `${where}: ${warning}`));
        if (scene.seconds !== undefined && scene.seconds > available + 0.05) {
          errors.push(
            `${where}: ${scene.seconds} s at ${speed}x from ${from} s needs ${(from + scene.seconds * speed).toFixed(2)} s of ${mine.file}, which is ${info.seconds.toFixed(2)} s long`,
          );
        }
      }
    } else if (scene.kind === "text") {
      durationMs = (scene.seconds ?? DEFAULT_SECONDS.text) * 1000;
      if (scene.lines.length < 1 || scene.lines.length > 2) errors.push(`${where}: lines needs one or two lines`);
    } else if (scene.kind === "end") {
      durationMs = (scene.seconds ?? DEFAULT_SECONDS.end) * 1000;
    } else {
      const recording = clipRecording(scene, shape);
      const timeline = timelines[recording];
      if (!timeline) {
        errors.push(`${where}: there is no recording "${recording}" (npm run record -- ${recording})`);
      } else {
        const speed = scene.speed ?? 1;
        if (!(speed > 0)) errors.push(`${where}: speed must be above 0`);
        const edit = editOf(recording, timeline);
        const stretch = resolveStretch(scene, recording, timeline);
        if (typeof stretch === "string") {
          errors.push(`${where}: ${stretch}`);
        } else {
          const startMs = edit.toOut(stretch.start);
          const endMs = Math.max(startMs, edit.toOut(stretch.end));
          clip = { startMs, endMs, speed };
          const naturalMs = (endMs - startMs) / speed;
          durationMs = (scene.seconds ?? naturalMs / 1000) * 1000;
          if (naturalMs < AD_MIN_SCENE_MS) errors.push(`${where}: the stretch of ${recording} is empty after the cuts`);
          if (scene.seconds !== undefined && scene.seconds * 1000 > naturalMs + 300) {
            warnings.push(`${where}: ${scene.seconds} s is longer than the stretch (${(naturalMs / 1000).toFixed(1)} s): it ends on a held picture`);
          }
        }
      }
    }
    if (durationMs > 0 && durationMs < AD_MIN_SCENE_MS) errors.push(`${where} is shorter than ${AD_MIN_SCENE_MS} ms`);
    if (index > 0 && transition === "fade" && durationMs < transitionMs * 2) {
      warnings.push(`${where} is shorter than two fades (${transitionMs * 2} ms)`);
    }
    return { scene, index, durationMs, transition, clip, video };
  });
  const totalMs = scenes.reduce((sum, item) => sum + item.durationMs, 0);
  if (totalMs > AD_WARN_SECONDS * 1000) {
    warnings.push(`The ad is ${(totalMs / 1000).toFixed(1)} s: social media ads work best at 15 to ${AD_WARN_SECONDS} s`);
  }
  if (totalMs > 0 && totalMs < 10000) warnings.push(`The ad is only ${(totalMs / 1000).toFixed(1)} s`);
  return { scenes, transitionMs, totalMs, errors, warnings };
}

// Warnings about what will not look right in a shape: text that wraps to more than two lines, and clips without a
// framing where the page's proportions differ from the shape's
export function shapeWarnings(
  ad: Ad,
  shape: AdShape,
  timelines: Record<string, Timeline | undefined>,
  media: Record<string, MediaInfo | undefined> = {},
): string[] {
  const layout = adLayout(shape);
  const warnings: string[] = [];
  const check = (index: number, what: string, text: string, size: number) => {
    const perLine = charsPerLine(layout, size);
    const rows = Math.ceil(text.length / perLine);
    if (rows > 2) {
      warnings.push(`Scene ${index + 1} ${what} "${text}" (${text.length} characters) needs about ${rows} lines in ${shape}: shorten it (about ${perLine * 2} fit in two)`);
    }
  };
  ad.scenes.forEach((scene, index) => {
    if (scene.kind === "text") {
      scene.lines.forEach((line) => check(index, "line", line, layout.hook));
      if (scene.sub) check(index, "sub-line", scene.sub, layout.sub);
    } else if (scene.kind === "end") {
      check(index, "line", scene.line, layout.line);
      check(index, "sub-line", endSub(scene), layout.sub);
    } else if (scene.kind === "video") {
      const mine = videoFor(scene, shape);
      const text = typeof scene.text === "string" ? scene.text : scene.text?.text;
      if (text) text.split("\n").forEach((line) => check(index, "text", line, layout.line));
      const info = media[mine.file];
      if (info && mine.frame !== "phone" && !mine.focus?.[shape]) {
        const picture = info.width / info.height;
        if (Math.abs(Math.log(picture / (layout.width / layout.height))) > 0.15) {
          warnings.push(
            `Scene ${index + 1} (${mine.file}) has no frame or focus for ${shape}: its picture is ${info.width}x${info.height}, so only the middle of it shows`,
          );
        }
      }
      if (info && mine.frame === "phone" && info.width > info.height) {
        warnings.push(`Scene ${index + 1} (${mine.file}) is framed as a phone but is a landscape picture (${info.width}x${info.height})`);
      }
      if (info && info.hasAudio === false && scene.audio) warnings.push(`Scene ${index + 1} (${mine.file}) asks for its sound, but the file has none`);
    } else {
      const text = typeof scene.text === "string" ? scene.text : scene.text?.text;
      if (text) check(index, "text", text, layout.line);
      const recording = clipRecording(scene, shape);
      const timeline = timelines[recording];
      if (timeline && !scene.focus?.[shape]) {
        const page = timeline.viewport.width / timeline.viewport.height;
        if (Math.abs(Math.log(page / (layout.width / layout.height))) > 0.15) {
          warnings.push(
            `Scene ${index + 1} (${recording}) has no focus for ${shape}: its page is ${timeline.viewport.width}x${timeline.viewport.height}, so only the middle of it shows`,
          );
        }
      }
    }
  });
  return warnings;
}

// ---- framing ------------------------------------------------------------------------------------------------

export type Window = { cx: number; cy: number; width: number; height: number };

// The part of the page (CSS pixels) shown for a focus in a frame of this proportion (width / height)
export function focusWindow(focus: Focus | undefined, viewport: { width: number; height: number }, aspect: number): Window {
  const rect = !focus
    ? { x: 0, y: 0, width: viewport.width, height: viewport.height }
    : focus.px
      ? focus
      : { x: focus.x * viewport.width, y: focus.y * viewport.height, width: focus.width * viewport.width, height: focus.height * viewport.height };
  let height = Math.max(rect.height, rect.width / aspect);
  let width = height * aspect;
  const fit = Math.min(1, viewport.width / width, viewport.height / height);
  width *= fit;
  height *= fit;
  const cx = Math.min(viewport.width - width / 2, Math.max(width / 2, rect.x + rect.width / 2));
  const cy = Math.min(viewport.height - height / 2, Math.max(height / 2, rect.y + rect.height / 2));
  return { cx, cy, width, height };
}

const easeInOut = (x: number) => (x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2);

// The window at a point of the scene (progress 0 to 1): still for one focus, an eased move for two (the size moves in
// log space, so a push-in feels even)
export function windowAt(move: FocusMove | undefined, viewport: { width: number; height: number }, aspect: number, progress: number): Window {
  if (!Array.isArray(move)) return focusWindow(move, viewport, aspect);
  const a = focusWindow(move[0], viewport, aspect);
  const b = focusWindow(move[1], viewport, aspect);
  const p = easeInOut(Math.min(1, Math.max(0, progress)));
  const width = Math.exp(Math.log(a.width) + (Math.log(b.width) - Math.log(a.width)) * p);
  const height = width / aspect;
  return {
    width,
    height,
    cx: Math.min(viewport.width - width / 2, Math.max(width / 2, a.cx + (b.cx - a.cx) * p)),
    cy: Math.min(viewport.height - height / 2, Math.max(height / 2, a.cy + (b.cy - a.cy) * p)),
  };
}

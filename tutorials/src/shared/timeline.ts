// What a recording leaves behind for the video (public/recordings/<name>/timeline.json). Every time is in
// milliseconds from the start of the recording, every position in CSS pixels of the page's viewport.

export type Box = { x: number; y: number; width: number; height: number };

export type Action = {
  t: number;
  kind: "click" | "type" | "scroll" | "drag";
  x: number;
  y: number;
  // The element acted on, which the camera frames
  box?: Box;
};

export type Highlight = { t: number; durationMs: number; box: Box; label?: string };

export type OverlayPosition = "top-right" | "top-left" | "bottom-left" | "bottom-right" | "center";

// From overlay(): a text card or callout shown over the page (without dimming the rest of the screen)
export type Overlay = {
  t: number;
  step?: string;
  text: string;
  title?: string;
  position?: OverlayPosition;
  durationMs: number;
};

// Every line of the script that does something (a click, typing, a map gesture, say, highlight, pause, showPdf), named
// "<chapter> #<n>": the n-th such line since the chapter("...") line ("Start #<n>" before the first chapter). The
// timing file (scripts/<name>.timing.ts) refers to steps by these names, which stay the same when the script is
// recorded again, as long as the chapter's own lines are not changed.
export type Step = {
  t: number;
  id: string;
  label: string;
  // The script's line (scripts/<name>.ts, from 1) the step comes from; missing in recordings made before this
  line?: number;
  // When the step was entered, before it waited for the page to stand still (t is after the wait, where the camera has
  // moved to the target and the action is about to run), and when it returned (after its pause). Missing in recordings
  // made before narrate(): the edit then does not know the waiting time and cannot tie a line to the action.
  begin?: number;
  end?: number;
};

// From say(): where a narration line belongs. The voice is made afterwards (npm run narrate), and the video makes
// room for it, so the recording does not wait for it.
export type Say = {
  t: number;
  step: string;
  // The words as they are said and shown: without the {braces} that mark a phrase (marks)
  text: string;
  spoken?: string;
  wait: boolean;
  // Phrases marked with {braces} in the script: character ranges of text, in order (see marks.ts)
  marks?: { from: number; to: number }[];
  // A line that is not about an action on the screen (an introduction, what a replay shows): not warned about
  aside?: boolean;
  // From narrate(): the line is tied to the steps of its block, so the edit places the voice and the picture so that each
  // action is seen as its phrase is spoken
  tie?: Tie;
};

// Where in the sentence the action belongs, when no phrase is marked: "start" (shortly after the sentence begins, by
// default), "end" (as the sentence ends), or a number of ms into the sentence
export type TieAnchor = "start" | "end" | number;

export type Tie = {
  // The steps run inside the block, in order (the line's own step is not among them)
  steps: string[];
  anchor?: TieAnchor;
};

// From camera(): "wide" shows the whole page until the next "auto"
export type CameraDirective = { t: number; mode: "wide" | "auto" };

// From pause(): time kept in the video although nothing happens
export type Hold = { t: number; durationMs: number };

// From showClip(): a video file from public/media/ shown in the video for a fixed stretch, over the page (which stands still behind it).
// The touches of a phone recording are fractions of the picture, seconds of the FILE (as in an advertisement's video scene)
export type ClipTap = { t: number; x: number; y: number };
export type Clip = {
  // When the stretch starts in the recording (the showClip step's own time) and the step's name
  t: number;
  step: string;
  file: string;
  // Where in the file it starts (seconds), and how long it plays in the video
  from: number;
  durationMs: number;
  // "phone": a portrait recording of a phone screen drawn as a phone in the middle of the frame, on the brand's background
  frame?: "phone";
  // The picture's size in pixels, from the file
  width: number;
  height: number;
  taps?: ClipTap[];
};

export type Frame = { t: number; file: string };

// From chapter(): the start of a phase of the tutorial
export type Chapter = { t: number; title: string };

// From startHidden()/endHidden(): steps that are performed but cut from the video
export type HiddenPart = { start: number; end: number };

export type EditSettings = {
  // A stretch without anything happening (no screen change, action, highlight or pause) longer than this
  // is shortened to keepGapMs
  minGapMs: number;
  keepGapMs: number;
  // How long the picture stays as it was at a click on the page (not on the map), with the cursor pressing: the page
  // often changes at once (a panel opening moves what was clicked), and the click would not be seen
  clickHoldMs: number;
};

export type Timeline = {
  name: string;
  title: string;
  subtitle?: string;
  series?: string;
  next?: string;
  // false: no background music; a path in public/: this track instead of the brand's
  music?: false | string;
  viewport: { width: number; height: number };
  durationMs: number;
  frames: Frame[];
  actions: Action[];
  highlights: Highlight[];
  overlays?: Overlay[];
  // Missing in recordings made before narration was added afterwards: those are recorded again
  steps: Step[];
  says: Say[];
  camera: CameraDirective[];
  holds: Hold[];
  // Missing in recordings made before showClip existed
  clips?: Clip[];
  // Missing in recordings made before chapters existed
  chapters?: Chapter[];
  // Missing in recordings made before hidden parts existed
  hidden?: HiddenPart[];
  // The script's own settings, over DEFAULT_EDIT
  edit: Partial<EditSettings>;
  captions: boolean;
};

export const DEFAULT_EDIT: EditSettings = { minGapMs: 700, keepGapMs: 250, clickHoldMs: 400 };

// Whether something at recording time t happened in a hidden part (it is cut from the video)
// The end is where the video comes back: what happens right then (the next chapter's first line) is shown
export const isHidden = (timeline: Timeline, t: number) =>
  (timeline.hidden ?? []).some((part) => t >= part.start && t < part.end);

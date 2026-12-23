import type { Locator, Page } from "playwright";
import type { EditSettings, OverlayPosition, TieAnchor } from "../shared/timeline";

export type SayOptions = {
  // false: carry on with the next steps while the line is spoken (the next say() waits for it to finish)
  wait?: boolean;
  // How the line should sound when that differs from how it is written (captions show the written text)
  spoken?: string;
  // The line is not about an action on the screen (an introduction, what a running replay shows, a closing remark). A line
  // that overlaps no action and is not an aside is warned about by npm run steps -- <name> --lint and by render
  aside?: boolean;
};

export type NarrateOptions = {
  // How the line is spoken, as in say()
  spoken?: string;
  // Where in the sentence the action is seen when no phrase is marked: "start" (about a second in: the viewer hears what is
  // about to happen, then sees it; the default), "end" (as the sentence ends) or a number of ms into the sentence
  anchor?: TieAnchor;
  // false: the steps after the block do not wait for the line to be said (the next narrate() or say() still does). By default
  // they do, so the picture never moves on to the next thing while this line is still talking about this one
  wait?: boolean;
};

export type HighlightOptions = {
  label?: string;
  durationMs?: number;
  // false: carry on while the highlight shows
  wait?: boolean;
};

export type OverlayOptions = {
  title?: string;
  position?: OverlayPosition;
  durationMs?: number;
  // true: hold the picture still while the overlay is shown (false by default, so steps continue under it)
  wait?: boolean;
};

// The route editor's map, as the click recorder writes it (windows/capture.mjs). Positions in drag() and wheel() are
// pixels from the map's top left corner, times are milliseconds since the previous point.
export type MapSteps = {
  // Moves the map to exactly this view (after a gesture it is usually there already, or very nearly)
  view(lat: number, lng: number, zoom: number): Promise<void>;
  // Clicks the map at this point, wherever it is on screen
  click(lat: number, lng: number): Promise<void>;
  // Panning, or dragging a point: [x, y, ms] for each point of the path. at: where on the map the drag started, and
  // the zoom then (the recorder writes it), so it starts there however the map lies
  drag(path: [number, number, number][], anchor?: { at: [number, number]; zoom: number }): Promise<void>;
  // Wheel zooming: [x, y, deltaY, ms] for each tick
  // to: the zoom it came to (the recorder writes it): played as a zoom to there, around where it was made, as the
  // ticks' effect depends on their timing to the millisecond
  wheel(ticks: [number, number, number, number][], options?: { to?: number }): Promise<void>;
};

export type TutorialContext = {
  // The browser page. Paste what `npm run codegen` records here: page.getByRole(...).click() and so on.
  page: Page;
  say(text: string, options?: SayOptions): Promise<void>;
  // A line about an action: `block` holds the steps the sentence is about. The edit places the voice and the picture so that
  // each action is seen as its words are spoken, by default a moment after the sentence starts. {Braces} mark the phrase a
  // step belongs to: "Press {Connect segments}, then click {on the segment}." ties the first step of the block to the first
  // phrase and the second to the second (steps beyond the marks follow the last one). Without braces the block's first
  // step is the anchor. A block must have at least one step (not counting pause()); use say() for a line that is not about
  // an action. Blocks do not nest and hold no say().
  narrate(text: string, block: () => Promise<void>, options?: NarrateOptions): Promise<void>;
  highlight(target: Locator | string, options?: HighlightOptions): Promise<void>;
  // Shows a text card or callout over the page without dimming the rest of the screen (F7 when recording the clicks)
  overlay(text: string, options?: OverlayOptions): Promise<void>;
  // Keep a still moment in the video (stillness is cut otherwise)
  pause(ms: number): Promise<void>;
  // "wide" shows the whole page instead of zooming in, until camera("auto")
  camera(mode: "wide" | "auto"): void;
  // The start of a phase of the tutorial ("Placing the points"): a label in the video, and a chapter in
  // out/<name>-chapters.txt. The recorder writes these when you press F8.
  chapter(title: string): Promise<void>;
  // The steps between startHidden() and endHidden() are performed but cut from the video, which crossfades from the
  // last picture before to the page as it is after (for setting something up the tutorial is not about). The recorder
  // writes these when you press F9.
  startHidden(): Promise<void>;
  endHidden(): Promise<void>;
  // Shows a PDF's pages in the browser (the headless recording browser cannot): a path on the site such as a flight
  // order's download address, fetched logged in, or a file. Go back to the site with page.goto(...).
  // pages: only these pages (numbered from 1), width: the share of the window a page takes (0.7), or "page" for
  // each page whole.
  showPdf(source: string, options?: { width?: number | "page"; pages?: number[] }): Promise<void>;
  // Zooms a shown PDF page from where it is to the window's full width, with an area of it in the middle: y and
  // height as fractions of the page from its top (as pdfRegion). x and width: the part of the page that fills the
  // width (all of it by default, 0 and 1), such as the map without the page's margins. Over durationMs (1800).
  zoomPdf(
    number: number,
    band: { y: number; height: number; x?: number; width?: number },
    options?: { durationMs?: number },
  ): Promise<void>;
  // A page of the PDF shown, to scroll to or highlight
  pdfPage(number: number): Locator;
  // An area of a PDF page, to highlight: x, y, width and height as fractions of the page (0 to 1, from the top left)
  pdfRegion(number: number, region: { x: number; y: number; width: number; height: number }): Promise<Locator>;
  // Plays a video clip from public/media/ in the video for a fixed stretch, over the page, which stands still behind it: a phone recording
  // (frame: "phone") is drawn as a phone in the middle of the frame on the brand's background, with a ring at each touch of the file's
  // own <name>.taps.json (or `taps`, seconds of the file). `from`: where in the file it starts (seconds); `seconds`: how long it plays
  // (to the end of the file by default; a stretch the file cannot fill is an error). The stretch is kept whole in the edit (the still-gap
  // cutting leaves it) and the call returns when it is over. `says` are lines said at moments of the clip, `at` seconds into it
  // (asides: not waited for, so keep each short enough to end before the next one and before the clip does). A narration line
  // before it (say, narrate) is finished first. Not inside a narrate() block when it has `says`. In check it only validates the file.
  showClip(
    file: string,
    options?: {
      from?: number;
      seconds?: number;
      frame?: "phone";
      taps?: { t: number; x: number; y: number }[];
      says?: { at: number; text: string; spoken?: string }[];
    },
  ): Promise<void>;
  // Dialogs (confirm, alert, "leave this page?") are accepted; "dismiss" declines the next one instead
  nextDialog(answer: "accept" | "dismiss"): void;
  // The date offset days from the day it runs, as YYYY-MM-DD: for date fields, so what the tutorial creates is never
  // in the past (the recorder writes fill(`${day(7)}T18:00`) for a date picked a week after the day it recorded)
  day(offset?: number): string;
  map: MapSteps;
  // Runs one of the site's management commands (python manage.py <command> <args>), waits for it and returns what it printed:
  // the parsed JSON for a command run with --json (the way tutorial_flights makes a pilot fly a task), else the text. The
  // command is run through TUTORIAL_BACKEND_COMMAND (by default the development container's manage.py) and really runs in
  // check as well as in record: later steps depend on what it made. A command that takes a while belongs between
  // startHidden() and endHidden(). A failing command stops the script with what it said.
  backend(command: string, args?: string[], options?: { timeoutMs?: number }): Promise<any>;
  // The flight order of a contestant of a task the script has just made: asks the site to generate it unless it is
  // complete already, waits for it (ten to twenty seconds: do it between startHidden() and endHidden()), and returns the
  // path showPdf takes. Fails with the site's message when the generation fails, and after three minutes (timeoutMs)
  // when it does not finish (no Celery worker). saveTo also saves the PDF to that path (relative to tutorials/), for
  // npm run pdf-grid; regenerate makes it again when it exists. Really runs in check as well as in record.
  flightOrder(
    taskId: number,
    contestantId: number,
    options?: { saveTo?: string; regenerate?: boolean; timeoutMs?: number },
  ): Promise<string>;
  // The account the tool is logged in as (the tutorial account), so that no script types its e-mail address: pass
  // account.email as --owner. A login made by hand needs TUTORIAL_ACCOUNT_EMAIL.
  account: { readonly email: string; readonly displayName: string };
};

// What an earlier recording created and the next one would create again, removed (by exact name) before every
// recording: the replay then starts from the same state and does not find two of everything
export type CleanUp = {
  // Contests the tutorial creates (a fictional name only it uses): deleted only when the name is exact AND the tutorial account
  // created the contest, with its tasks and teams. A contest of that name made by anybody else stops the clean-up
  contests?: string[];
  routes?: string[];
  navigationTasks?: string[];
  // The contest the tasks are in: only that one is searched (quicker than all contests)
  contest?: string;
};

export type Tutorial = {
  title: string;
  subtitle?: string;
  // Which series the tutorial belongs to ("Route editor"): above the title, and in the header during the video
  series?: string;
  // The title of the tutorial to watch next, on the end screen
  next?: string;
  // For the upload (out/<name>-description.txt): what the video is about, as one to three short paragraphs (a string
  // is one paragraph). The first says what the task or feature is and who it is for; then what the video shows. Without
  // it the subtitle is used
  description?: string | string[];
  // "What you will learn": three to six short points, each something the viewer can do or understands afterwards
  learn?: string[];
  // The pages of the web application and of the documentation that the video is about, listed in the description. A
  // url that starts with "/" is a page of the application (https://app.airsports.no); otherwise give the whole address
  links?: { label: string; url: string }[];
  // The video's title for the upload (out/<name>-title.txt) when it should differ from "<title> | <series>"; YouTube
  // allows 100 characters
  videoTitle?: string;
  // Background music: the brand's track by default (src/remotion/brand.ts), false for none, or a file in public/
  music?: false | string;
  cleanUp?: CleanUp;
  // Path on the site the recording starts from
  startUrl?: string;
  // The page size this script is recorded at (CSS pixels), over TUTORIAL_WIDTH/TUTORIAL_HEIGHT in .env: 540x960 records
  // the site's phone layout, the natural source for a vertical advertisement. Its tutorial video shows the page as a
  // narrow window in the middle of the frame (the rest is background); step positions such as page.mouse are for this size
  viewport?: { width: number; height: number };
  captions?: boolean;
  edit?: Partial<EditSettings>;
  run(context: TutorialContext): Promise<void>;
};

export const defineTutorial = (tutorial: Tutorial) => tutorial;

// While a tutorial is recorded, everything in TutorialContext is also a global: steps pasted from the recorder work in
// run() without listing page, say, map, ... in its parameters
declare global {
  const page: TutorialContext["page"];
  const say: TutorialContext["say"];
  const narrate: TutorialContext["narrate"];
  const highlight: TutorialContext["highlight"];
  const overlay: TutorialContext["overlay"];
  const pause: TutorialContext["pause"];
  const camera: TutorialContext["camera"];
  const chapter: TutorialContext["chapter"];
  const startHidden: TutorialContext["startHidden"];
  const endHidden: TutorialContext["endHidden"];
  const showPdf: TutorialContext["showPdf"];
  const showClip: TutorialContext["showClip"];
  const zoomPdf: TutorialContext["zoomPdf"];
  const pdfPage: TutorialContext["pdfPage"];
  const pdfRegion: TutorialContext["pdfRegion"];
  const nextDialog: TutorialContext["nextDialog"];
  const day: TutorialContext["day"];
  const map: TutorialContext["map"];
  const backend: TutorialContext["backend"];
  const flightOrder: TutorialContext["flightOrder"];
  const account: TutorialContext["account"];
}

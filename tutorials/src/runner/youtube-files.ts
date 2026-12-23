import { existsSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { brand } from "../remotion/brand";
import type { Edit } from "../shared/edit";
import { INTRO_MS, OUTRO_MS, TRANSITION_MS } from "../shared/layout";
import type { Timeline } from "../shared/timeline";
import {
  addressProblem,
  chapterLines,
  uploadAddress,
  uploadTitle,
  youtubeChapters,
  youtubeDescription,
  YOUTUBE_TITLE_MAX,
  type UploadLink,
} from "../shared/youtube";
import { OUT_DIR, SCRIPTS_DIR } from "./config";
import type { Tutorial } from "./tutorial";

// The files that go with a tutorial's upload, written by every render and by `npm run youtube`:
//   out/<name>-title.txt         the video's title
//   out/<name>-description.txt   the description to paste: what the video teaches, the chapters, the pages of the
//                                application and documentation it is about, where to go from here
//   out/<name>-chapters.txt      the chapter list alone, in the form YouTube reads from a description
// The title, the text and the pages come from the script (videoTitle, description, links); the rest is the same for
// every video (src/remotion/brand.ts). YouTube shows chapters only when the first is at 0:00, there are at least three,
// and each is at least ten seconds; a list that breaks a rule is ignored whole. A chapter of the video that is shorter
// joins the one before it.

/** The script's own statement of what it is, when there is a script (a recording can outlive it). */
async function scriptOf(name: string): Promise<Partial<Tutorial>> {
  const file = path.join(SCRIPTS_DIR, `${name}.ts`);
  if (!existsSync(file)) return {};
  return ((await import(pathToFileURL(file).href)).default ?? {}) as Partial<Tutorial>;
}

export async function writeUploadFiles(
  name: string,
  timeline: Timeline,
  edit: Edit,
): Promise<{ title: string; description: string; chapters: string; warnings: string[] }> {
  const script = await scriptOf(name);
  const warnings: string[] = [];
  const offset = INTRO_MS - TRANSITION_MS;
  const totalDurationMs = INTRO_MS + edit.durationMs + OUTRO_MS - 2 * TRANSITION_MS;
  const youtube = youtubeChapters(
    edit.chapters.map((chapter) => ({ t: offset + chapter.t, title: chapter.title })),
    totalDurationMs,
  );
  for (const chapter of youtube.merged) {
    warnings.push(`chapter "${chapter.title}" is shorter than ten seconds and is part of "${chapter.into}" in the list`);
  }
  if (youtube.problem) warnings.push(youtube.problem);

  const title = uploadTitle({ title: timeline.title, series: timeline.series, videoTitle: script.videoTitle }, brand.name);
  if (title.length > YOUTUBE_TITLE_MAX) warnings.push(`the title is ${title.length} characters; YouTube allows ${YOUTUBE_TITLE_MAX}: set videoTitle in the script`);

  const text = script.description ?? timeline.subtitle ?? "";
  if (!script.description) warnings.push("the script has no description: the subtitle is used (write two or three short paragraphs)");
  const words = (Array.isArray(text) ? text.join(" ") : text).split(/\s+/).filter(Boolean).length;
  if (script.description && words < 40) warnings.push(`the description is ${words} words: say what the task or feature is, who it is for and what the video shows`);
  if (!script.learn?.length) warnings.push('the script has no "learn" points: three to six things the viewer can do afterwards');
  const hosts = [brand.site];
  const address = (link: UploadLink): UploadLink => {
    const url = uploadAddress(link.url, brand.app);
    const problem = addressProblem(url, hosts);
    if (problem) warnings.push(`link "${link.label}": ${problem}`);
    return { label: link.label, url };
  };
  const links = (script.links ?? []).map(address);
  if (links.length === 0) warnings.push("the script has no links: name the pages of the application and documentation the video is about");
  const general = brand.endScreen.links.map((link) => address({ label: link.label, url: link.value }));

  mkdirSync(OUT_DIR, { recursive: true });
  const files = {
    title: path.join(OUT_DIR, `${name}-title.txt`),
    description: path.join(OUT_DIR, `${name}-description.txt`),
    chapters: path.join(OUT_DIR, `${name}-chapters.txt`),
  };
  writeFileSync(files.title, `${title}\n`);
  writeFileSync(files.description, youtubeDescription({ text, learn: script.learn, chapters: youtube.chapters, links, general, product: brand.name }));
  writeFileSync(files.chapters, chapterLines(youtube.chapters).join("\n") + "\n");
  // The one file an earlier version wrote in place of the title and the description
  rmSync(path.join(OUT_DIR, `${name}-youtube.txt`), { force: true });
  for (const warning of warnings) console.warn(`Upload files: ${warning}`);
  return { ...files, warnings };
}

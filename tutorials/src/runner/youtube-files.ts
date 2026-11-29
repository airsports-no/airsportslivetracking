import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { brand } from "../remotion/brand";
import type { Edit } from "../shared/edit";
import { INTRO_MS, OUTRO_MS, TRANSITION_MS } from "../shared/layout";
import type { Timeline } from "../shared/timeline";
import { chapterLines, youtubeChapters, youtubeDescription } from "../shared/youtube";
import { OUT_DIR } from "./config";

// The files that go with a tutorial's upload to YouTube, written by every render and by `npm run youtube`:
//   out/<name>-chapters.txt   the chapter list in the form YouTube reads from a description
//   out/<name>-youtube.txt    a description to paste: title, the chapters, where to go from here
// YouTube shows chapters only when the first is at 0:00, there are at least three, and each is at least ten seconds;
// a list that breaks a rule is ignored whole. A chapter of the video that is shorter joins the one before it.
export function writeYoutubeFiles(name: string, timeline: Timeline, edit: Edit): { chapters: string; description: string } {
  const offset = INTRO_MS - TRANSITION_MS;
  const totalDurationMs = INTRO_MS + edit.durationMs + OUTRO_MS - 2 * TRANSITION_MS;
  const youtube = youtubeChapters(
    edit.chapters.map((chapter) => ({ t: offset + chapter.t, title: chapter.title })),
    totalDurationMs,
  );
  mkdirSync(OUT_DIR, { recursive: true });
  const chapters = path.join(OUT_DIR, `${name}-chapters.txt`);
  const description = path.join(OUT_DIR, `${name}-youtube.txt`);
  writeFileSync(chapters, chapterLines(youtube.chapters).join("\n") + "\n");
  writeFileSync(
    description,
    youtubeDescription({
      title: timeline.title,
      subtitle: timeline.subtitle,
      series: timeline.series,
      chapters: youtube.chapters,
      links: brand.endScreen.links,
    }),
  );
  for (const chapter of youtube.merged) {
    console.log(`YouTube chapters: "${chapter.title}" is shorter than ten seconds and is part of "${chapter.into}" in the list`);
  }
  if (youtube.problem) console.warn(`YouTube chapters: ${youtube.problem}`);
  return { chapters, description };
}

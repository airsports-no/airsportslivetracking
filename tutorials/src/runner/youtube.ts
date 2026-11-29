import { readFileSync } from "node:fs";
import { computeEdit } from "../shared/edit";
import { tutorialName } from "./config";
import { loadTiming, loadTimeline, loadVoice } from "./narrate";
import { writeYoutubeFiles } from "./youtube-files";

// npm run youtube -- <tutorial>
//
// Writes the files for the upload to YouTube from the recording as it stands, without rendering: the chapter list and
// the description (see youtube-files.ts). A render writes the same files, so this is for an older render or a look
// before one.

const name = tutorialName(process.argv.slice(2).find((argument) => !argument.startsWith("--")));
if (!name) {
  console.error("Usage: npm run youtube -- <tutorial name>");
  process.exit(1);
}
const timeline = loadTimeline(name);
const edit = computeEdit(timeline, loadVoice(name), await loadTiming(name));
const files = writeYoutubeFiles(name, timeline, edit);
console.log(`\n${files.description}\n`);
console.log(readFileSync(files.description, "utf8"));

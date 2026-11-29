import { readFileSync } from "node:fs";
import { computeEdit } from "../shared/edit";
import { tutorialName } from "./config";
import { loadTiming, loadTimeline, loadVoice } from "./narrate";
import { writeUploadFiles } from "./youtube-files";

// npm run youtube -- <tutorial>
//
// Writes the files for the upload from the recording and the script as they stand, without rendering: the title, the
// description and the chapter list (see youtube-files.ts). A render writes the same files, so this is for an older render or a look
// before one.

const name = tutorialName(process.argv.slice(2).find((argument) => !argument.startsWith("--")));
if (!name) {
  console.error("Usage: npm run youtube -- <tutorial name>");
  process.exit(1);
}
const timeline = loadTimeline(name);
const edit = computeEdit(timeline, loadVoice(name), await loadTiming(name));
const files = await writeUploadFiles(name, timeline, edit);
console.log(`\n${files.title}\n${readFileSync(files.title, "utf8")}`);
console.log(`${files.description}\n${readFileSync(files.description, "utf8")}`);

import { existsSync, mkdirSync, readdirSync, rmSync, symlinkSync } from "node:fs";
import path from "node:path";
import { ROOT } from "./config";

// A public folder for one render: links to public/'s own entries, except that recordings/ holds only the recording of the
// video being made. Remotion lists at most 10000 files of its public folder, and all recordings together pass that.
// Made anew each time under .cache/ (not in git); nothing in public/ is touched.
export function renderPublicDir(name: string): string {
  const source = path.join(ROOT, "public");
  const target = path.join(ROOT, ".cache", "render-public", name);
  rmSync(target, { recursive: true, force: true }); // removes the links, never what they point to
  mkdirSync(path.join(target, "recordings"), { recursive: true });
  for (const entry of readdirSync(source)) {
    if (entry !== "recordings") symlinkSync(path.join(source, entry), path.join(target, entry));
  }
  const recording = path.join(source, "recordings", name);
  if (existsSync(recording)) symlinkSync(recording, path.join(target, "recordings", name));
  return target;
}

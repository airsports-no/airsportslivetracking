import { spawnSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { MEDIA_DIR } from "../shared/ad";
import { parseTapsFile, resolveClip, type ClipOptions, type ResolvedClip } from "../shared/clip";
import { ROOT } from "./config";

// showClip(file, options): reads public/media/<file> (picture size and length with ffprobe, the touches of its own <name>.taps.json) and
// validates the stretch (shared/clip.ts). Throws with every problem, returns the resolved clip and its warnings. Used by the recording
// and by npm run check, so a missing file or a stretch longer than the file stops the script early.
export function loadClip(file: string, options: ClipOptions = {}): ResolvedClip {
  const mediaFile = path.join(ROOT, "public", MEDIA_DIR, file);
  if (!existsSync(mediaFile)) throw new Error(`showClip: there is no video file public/${MEDIA_DIR}/${file}`);
  const probe = spawnSync("ffprobe", ["-v", "error", "-show_entries", "stream=codec_type,width,height:format=duration", "-of", "json", mediaFile], { encoding: "utf8" });
  let width = 0;
  let height = 0;
  let seconds = 0;
  try {
    const data = JSON.parse(probe.stdout) as { streams: { codec_type: string; width?: number; height?: number }[]; format: { duration: string } };
    const video = data.streams.find((stream) => stream.codec_type === "video");
    width = video?.width ?? 0;
    height = video?.height ?? 0;
    seconds = Number(data.format.duration);
  } catch {
    throw new Error(`showClip: public/${MEDIA_DIR}/${file} cannot be read as a video (is ffprobe installed?)`);
  }
  const tapsFile = mediaFile.replace(/\.[^./]+$/, ".taps.json");
  const taps = existsSync(tapsFile) ? parseTapsFile(readFileSync(tapsFile, "utf8")) : undefined;
  const resolved = resolveClip(file, options, { width, height, seconds, taps });
  if (resolved.errors.length) throw new Error(`showClip: ${resolved.errors.join("; ")}`);
  return resolved;
}

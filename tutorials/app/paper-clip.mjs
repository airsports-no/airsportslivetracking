#!/usr/bin/env node
// Makes the footage of a REAL document (a page of a flight order, from `npm run pdf-pages -- <file.pdf> 3`) lying on a wooden table like the
// generated clubhouse's: the whole sheet first, then a push-in on its map. Output: public/media/<name>-<shape>.mp4 (30 fps, no sound).
//
//   node app/paper-clip.mjs out/fo-fly-page-4.png fly-flightorder [seconds]
//
// The sheet's placement (x, y of its top left and its width, px of the frame) at the start and at the end of the push is set per shape
// below: the text of the ad scene sits in the part of the frame the key part of the map has been kept out of (vertical: text at the top;
// square: text at the bottom; wide: text on the left half). Change the numbers for another page or another text placement.
import { spawnSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const [pageArg, name, secondsArg] = process.argv.slice(2);
if (!pageArg || !name) {
  console.error("usage: node app/paper-clip.mjs <page.png> <name> [seconds]");
  process.exit(1);
}
const seconds = Number(secondsArg ?? 3.35);
const SHAPES = {
  vertical: { w: 1080, h: 1920, from: { x: 60, y: 500, w: 960 }, to: { x: -365, y: 460, w: 1560 } },
  square: { w: 1080, h: 1080, from: { x: 200, y: 60, w: 680 }, to: { x: -330, y: -330, w: 1500 } },
  wide: { w: 1920, h: 1080, from: { x: 1086, y: 40, w: 707 }, to: { x: 709, y: -172, w: 1250 } },
};
const HOLD = 0.75; // the whole sheet stands still first
const PUSH = 1.7; // then the push-in
const page = path.resolve(root, pageArg);
for (const [shape, s] of Object.entries(SHAPES)) {
  const e = `(st(0,clip((t-${HOLD})/${PUSH},0,1));ld(0)*ld(0)*(3-2*ld(0)))`;
  const lerp = (a, b) => `(${a}+(${b}-${a})*${e})`;
  const width = lerp(s.from.w, s.to.w);
  const x = lerp(s.from.x, s.to.x);
  const y = lerp(s.from.y, s.to.y);
  const bg = `[0:v]scale=${s.w}:${s.h},format=rgb24,geq=r='150-95*hypot((X-W*0.45)/W,(Y-H*0.4)/H)*1.9':g='96-62*hypot((X-W*0.45)/W,(Y-H*0.4)/H)*1.9':b='50-32*hypot((X-W*0.45)/W,(Y-H*0.4)/H)*1.9',noise=alls=7:allf=t,format=yuv420p`;
  const filter = [
    `${bg}[bg]`,
    `[1:v]format=rgba,pad=iw+16:ih+16:8:8:color=0xdcdcdcff,split[a][b]`,
    // The shadow: the sheet in black, soft, a little down and to the right
    `[b]colorchannelmixer=rr=0:gg=0:bb=0:aa=0.55,boxblur=14:3[sh]`,
    `[sh]scale=w='${width}':h=-2:eval=frame[shs]`,
    `[a]scale=w='${width}':h=-2:eval=frame[pg]`,
    `[bg][shs]overlay=x='${x}+14':y='${y}+22':eval=frame:format=auto[t1]`,
    `[t1][pg]overlay=x='${x}':y='${y}':eval=frame:format=auto,format=yuv420p`,
  ].join(";");
  const out = path.join(root, "public/media", `${name}-${shape}.mp4`);
  const result = spawnSync("ffmpeg", ["-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=16x16:r=30", "-loop", "1", "-framerate", "30", "-i", page, "-filter_complex", filter, "-t", String(seconds), "-an", "-c:v", "libx264", "-preset", "slow", "-crf", "22", "-movflags", "+faststart", out], { encoding: "utf8" });
  if (result.status !== 0) {
    console.error(shape, result.stderr);
    process.exit(1);
  }
  console.log(`${out}`);
}

#!/usr/bin/env node
// Runs `tsc --noEmit -p .` and fails only on type errors that are not in the
// committed baseline (tsc-baseline.txt). The codebase has pre-existing type
// errors; this keeps new ones out without having to fix them all first.
//
// Each error is normalised to "file: TSxxxx: first message line", without
// line/column numbers, so unrelated edits that shift lines don't break CI.
// Errors are counted per key, so a second identical error in the same file is
// still reported as new.
//
// Usage (from react_vite/):
//   node scripts/check-tsc-baseline.mjs           # check against the baseline
//   node scripts/check-tsc-baseline.mjs --update  # rewrite the baseline
//
// When errors are fixed, the script lists them as gone; run with --update to
// shrink the baseline.
import { spawnSync } from "node:child_process";
import { readFileSync, writeFileSync, existsSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const baselinePath = join(root, "tsc-baseline.txt");
const update = process.argv.includes("--update");

const tscBin = join(root, "node_modules", "typescript", "bin", "tsc");
const result = spawnSync(process.execPath, [tscBin, "--noEmit", "--pretty", "false", "-p", "."], {
  cwd: root,
  encoding: "utf8",
  maxBuffer: 64 * 1024 * 1024,
});
if (result.error) throw result.error;
const output = `${result.stdout}${result.stderr}`;

// "path(line,col): error TSnnnn: message" (continuation lines are indented and ignored).
const errorLine = /^(.+?)\(\d+,\d+\): error (TS\d+): (.*)$/;
// Errors without a location, e.g. "error TS5083: Cannot read file ...".
const globalError = /^error (TS\d+): (.*)$/;

// Messages can embed absolute paths (e.g. `import("/abs/path/types").Contestant`);
// strip the checkout location so the baseline is the same on every machine.
const rootPrefix = root.replace(/\\/g, "/").replace(/\/?$/, "/");
const relative = (text) => text.replace(/\\/g, "/").split(rootPrefix).join("");

const errors = []; // { key, location }
for (const line of output.split(/\r?\n/)) {
  let m = errorLine.exec(line);
  if (m) {
    const file = relative(m[1]);
    errors.push({ key: `${file}: ${m[2]}: ${relative(m[3]).trim()}`, location: relative(line.split(": error")[0]) });
    continue;
  }
  m = globalError.exec(line);
  if (m) errors.push({ key: `<global>: ${m[1]}: ${relative(m[2]).trim()}`, location: "<global>" });
}
errors.sort((a, b) => (a.key < b.key ? -1 : a.key > b.key ? 1 : 0));
const current = errors.map((e) => e.key);

if (result.status !== 0 && current.length === 0) {
  console.error("tsc failed without reporting any parseable errors:\n" + output);
  process.exit(1);
}

if (update) {
  writeFileSync(baselinePath, current.length ? current.join("\n") + "\n" : "");
  console.log(`Wrote ${current.length} errors to tsc-baseline.txt`);
  process.exit(0);
}

const baseline = existsSync(baselinePath)
  ? readFileSync(baselinePath, "utf8").split(/\r?\n/).filter((l) => l.trim() !== "")
  : [];

const counts = new Map();
for (const key of baseline) counts.set(key, (counts.get(key) ?? 0) + 1);

const added = [];
for (const error of errors) {
  const n = counts.get(error.key) ?? 0;
  if (n > 0) counts.set(error.key, n - 1);
  else added.push(error);
}
const gone = [];
for (const [key, n] of counts) for (let i = 0; i < n; i++) gone.push(key);

if (gone.length) {
  console.log(`${gone.length} baselined type error(s) no longer occur; shrink the baseline with`);
  console.log("`node scripts/check-tsc-baseline.mjs --update`:");
  for (const key of gone) console.log(`  - ${key}`);
}

if (added.length) {
  console.error(`\n${added.length} new type error(s) not in tsc-baseline.txt:`);
  for (const error of added) console.error(`  + ${error.location}: ${error.key}`);
  console.error("\nFix them (preferred), or if they are unavoidable, run with --update and commit tsc-baseline.txt.");
  process.exit(1);
}

console.log(`tsc: no new type errors (${current.length} baselined error(s) remain).`);

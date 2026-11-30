import { existsSync, mkdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { chromium, type Browser, type Locator } from "playwright";
import { AUTH_FILE, OUT_DIR, SCRIPTS_DIR, settings, tutorialName } from "./config";
import { cleanUp } from "./cleanup";
import { loadClip } from "./clip";
import { scriptNames, siteProblem } from "./site";
import type { Tutorial, TutorialContext } from "./tutorial";

// npm run check [-- <tutorial> ...]
//
// Do the tutorials still work against the current website? Plays each script's steps (all of scripts/*.ts, or the
// named ones) in a headless browser as fast as is reliable, with no frames, no voice and no video, and reports per
// script OK or the first failing step: its line in the script, the step, the error and a screenshot of the page.
// Exit code 1 if any script fails.
//
// The steps are played by the same code as the steps before a chapter when a chapter is re-recorded
// (replayHelpers in windows/capture.mjs): narration, highlights and pauses are skipped, map steps go straight to their
// result. A highlight only has to find its element. The check still changes the site's data like a recording does (it
// creates the route or task the tutorial makes), so each script's cleanUp runs first, as in npm run record.

const TIMEOUT_MS = Number(process.env.TUTORIAL_CHECK_TIMEOUT_MS || 15000);
const FAILED_DIR = path.join(OUT_DIR, "check");

const requested = process.argv.slice(2).filter((argument) => !argument.startsWith("--"));
const names = requested.length > 0 ? requested.map((argument) => tutorialName(argument)!) : scriptNames();

type Failure = { line?: number; code?: string; message: string; screenshot?: string };

const problem = await siteProblem();
if (problem) {
  console.error(`check cannot start: ${problem}`);
  process.exit(1);
}

// Imported after Playwright is loaded: capture.mjs switches Playwright's debug mode on when it is loaded first
const { replayHelpers } = (await import(pathToFileURL(path.join(SCRIPTS_DIR, "..", "windows", "capture.mjs")).href)) as {
  replayHelpers: (page: import("playwright").Page) => TutorialContext;
};

console.log(
  `Checking ${names.length} tutorial(s) against ${settings.baseUrl}. Like a recording, this changes the site's data: ` +
    "what a tutorial creates is removed first (its cleanUp), then created again by the replay.\n",
);

mkdirSync(FAILED_DIR, { recursive: true });
const browser: Browser = await chromium.launch({ headless: true });
const results: { name: string; failure?: Failure; seconds: number }[] = [];

for (const name of names) {
  const started = Date.now();
  const failure = await checkOne(name);
  const seconds = (Date.now() - started) / 1000;
  results.push({ name, failure, seconds });
  if (!failure) {
    console.log(`  OK       ${name} (${seconds.toFixed(1)} s)`);
  } else {
    console.log(`  FAILED   ${name} (${seconds.toFixed(1)} s)`);
    console.log(`           at:         scripts/${name}.ts${failure.line ? `:${failure.line}` : ""}`);
    if (failure.code) console.log(`           step:       ${failure.code}`);
    console.log(`           error:      ${failure.message.split("\n").join("\n                       ")}`);
    if (failure.screenshot) console.log(`           screenshot: ${path.relative(process.cwd(), failure.screenshot)}`);
  }
}
await browser.close();

const failed = results.filter((result) => result.failure);
console.log(`\n${results.length - failed.length} of ${results.length} tutorial(s) OK${failed.length ? `; failed: ${failed.map((result) => result.name).join(", ")}` : ""}`);
process.exit(failed.length > 0 ? 1 : 0);

async function checkOne(name: string): Promise<Failure | undefined> {
  const file = path.join(SCRIPTS_DIR, `${name}.ts`);
  if (!existsSync(file)) return { message: `There is no script scripts/${name}.ts` };
  let tutorial: Tutorial;
  try {
    tutorial = (await import(pathToFileURL(file).href)).default;
  } catch (error) {
    return { message: `The script does not load: ${error instanceof Error ? error.message : error}` };
  }
  if (typeof tutorial?.run !== "function") return { message: "The script has no default export from defineTutorial({ ... run() })" };

  try {
    await cleanUp(tutorial.cleanUp);
  } catch (error) {
    return { message: `Clean-up failed: ${error instanceof Error ? error.message : error}` };
  }

  const context = await browser.newContext({
    baseURL: settings.baseUrl,
    viewport: tutorial.viewport ?? settings.viewport,
    storageState: AUTH_FILE,
    ...(settings.geolocation
      ? {
          geolocation: {
            latitude: Number(settings.geolocation.split(",")[0]),
            longitude: Number(settings.geolocation.split(",")[1]),
          },
          permissions: ["geolocation"],
        }
      : {}),
  });
  context.setDefaultTimeout(TIMEOUT_MS);
  // As when recording: links and windows that would open a new tab open in this one, and dialogs are accepted
  await context.addInitScript(`(() => {
    document.addEventListener("click", (event) => {
      const link = event.target && event.target.closest && event.target.closest("a[target]");
      if (link && link.target !== "_self") link.target = "_self";
    }, true);
    window.open = (url) => { if (url) window.location.assign(url); return window; };
  })();`);
  const page = await context.newPage();
  let nextDialog: "accept" | "dismiss" = "accept";
  page.on("dialog", (dialog) => {
    const answer = nextDialog;
    nextDialog = "accept";
    (answer === "accept" ? dialog.accept() : dialog.dismiss()).catch(() => undefined);
  });

  const helpers = replayHelpers(page);
  const context2: TutorialContext = {
    ...helpers,
    nextDialog: (answer) => {
      nextDialog = answer;
    },
    // Only validated: the file is there, the stretch fits it, the touches are in the picture
    async showClip(file: string, options?: Parameters<TutorialContext["showClip"]>[1]) {
      loadClip(file, options);
    },
    // The replay skips highlights; here the element must at least be there
    async highlight(target: Locator | string) {
      await (typeof target === "string" ? page.locator(target) : target).waitFor({ state: "visible" });
    },
  };

  const scriptLines = readFileSync(file, "utf8").split(/\r?\n/);
  const escaped = name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  try {
    await page.goto(tutorial.startUrl ?? "/");
    await page.waitForLoadState("networkidle").catch(() => undefined);
    if (/\/(accounts\/)?login/.test(new URL(page.url()).pathname) && !/login/.test(tutorial.startUrl ?? "")) {
      throw new Error(`The site asks for a login (${page.url()}): npm run login`);
    }
    Object.assign(globalThis, context2);
    await tutorial.run(context2);
    await context.close();
    return undefined;
  } catch (error) {
    const stack = error instanceof Error ? (error.stack ?? "") : "";
    const line = Number(stack.match(new RegExp(`scripts[\\\\/]${escaped}\\.ts:(\\d+):\\d+`))?.[1]) || undefined;
    const screenshot = path.join(FAILED_DIR, `${name}-failed.png`);
    await page.screenshot({ path: screenshot }).catch(() => undefined);
    await context.close().catch(() => undefined);
    const message = (error instanceof Error ? error.message : String(error)).replace(/\x1b\[[0-9;]*m/g, "").split("\n").slice(0, 14).join("\n");
    return { line, code: line ? scriptLines[line - 1]?.trim() : undefined, message, screenshot };
  }
}

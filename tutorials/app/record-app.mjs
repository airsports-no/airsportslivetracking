#!/usr/bin/env node
// Films the Air Sports Live Tracking MOBILE APP on an Android emulator, for tutorial and advertisement videos.
// See app/README.md. Everything runs on this machine; nothing is sent to production (the debug build of the app is pointed at the
// local development site and a local Traccar, see "The debug switch" in the README).
//
//   node app/record-app.mjs up                 boot the emulator (if needed), install the app, configure it, clean the device
//   node app/record-app.mjs seed [--ahead M] [--past N]   give the tutorial account flights (a flight M minutes ahead, negative: on now)
//   node app/record-app.mjs clip <scenario|clip>...       record scenarios (home, live) or one of their clips
//   node app/record-app.mjs sheet              contact sheet of the stills of the clips made
//   node app/record-app.mjs down               shut the emulator down
//   node app/record-app.mjs all                up, every scenario, sheet, down
//   node app/record-app.mjs play <file.gpx>    play a GPX track into the emulator's GPS in real time
//   node app/record-app.mjs shot <name>        one screenshot to <out>/shots/<name>.png
//   node app/record-app.mjs tap "<text>"       tap the element with that text (debugging a scenario)
//
// Parameters (flags, or environment variables in capitals with underscores): see PARAMETERS below.
import { spawn, spawnSync } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { homedir, tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(here, "../..");

// ---------------------------------------------------------------------------------------------------------------------------
// Parameters
// ---------------------------------------------------------------------------------------------------------------------------
const PARAMETERS = {
  sdk: [process.env.ANDROID_HOME || path.join(homedir(), "Android/Sdk"), "Android SDK folder (ANDROID_HOME)"],
  avd: ["aslt_pixel", "name of the AVD (made by `up` if it does not exist)"],
  device: ["pixel_6", "avdmanager device profile used when the AVD is made (1080x2400)"],
  image: ["system-images;android-35;google_apis;x86_64", "system image used when the AVD is made"],
  "adb-port": [process.env.ANDROID_ADB_SERVER_PORT || "15037", "port of the adb server (not 5037: on this machine something else listens there)"],
  "emulator-port": ["5554", "console port of the emulator (adb serial emulator-<port>)"],
  window: [false, "show the emulator window (default: headless)"],
  "app-repo": [process.env.AIRSPORTS_MOBILE_REPO || path.resolve(repoRoot, "../airsports_mobile"), "the mobile app repository"],
  apk: ["", "debug APK to install (default: <app-repo>/androidApp/build/outputs/apk/debug/androidApp-debug.apk)"],
  build: [false, "build the debug APK first (./gradlew :androidApp:assembleDebug in <app-repo>)"],
  "java-home": [process.env.JAVA_HOME || path.join(homedir(), "jdk/jdk-21"), "JDK for the build"],
  container: ["tracker_daphne", "Docker container that runs the site's manage.py"],
  "processor-container": ["tracker_processor", "Docker container whose Traccar login works (it registers the account's tracking device)"],
  owner: ["tutorials@demo.invalid", "the tutorial account"],
  contest: ["", "contest of --task (default: the account's own contest \"Starmoen Club Day\", made by the command)"],
  task: ["", "a task of another contest the account manages, for the flights (default: the own contest's; never the demonstration contest)"],
  site: ["http://localhost:8002", "the site, as the host reaches it (the emulator gets it through `adb reverse`)"],
  traccar: ["5055", "Traccar's OsmAnd port on the host (reversed into the emulator)"],
  out: [path.join(repoRoot, "tutorials/out/app"), "where clips, stills and the contact sheet go"],
  night: ["no", "yes: the phone's dark theme; no: light"],
  clock: ["", "HHMM for the status bar's clock (default: the time of the moment, frozen)"],
  seconds: ["", "length of a clip in seconds (default: the scenario's own)"],
};
const argv = process.argv.slice(2);
const positional = [];
const flags = {};
for (let i = 0; i < argv.length; i++) {
  const a = argv[i];
  if (a.startsWith("--")) {
    const name = a.slice(2);
    if (!(name in PARAMETERS) && !["ahead", "past"].includes(name)) die(`unknown option --${name}`);
    const boolean = typeof PARAMETERS[name]?.[0] === "boolean";
    flags[name] = boolean ? true : argv[++i];
  } else positional.push(a);
}
function die(message) {
  console.error("record-app: " + message);
  process.exit(1);
}
const param = (name) => {
  if (flags[name] !== undefined) return flags[name];
  const env = process.env[name.toUpperCase().replace(/-/g, "_")];
  return env !== undefined && env !== "" ? env : PARAMETERS[name][0];
};

const SDK = param("sdk");
const ADB = path.join(SDK, "platform-tools/adb");
const SERIAL = `emulator-${param("emulator-port")}`;
const PACKAGE = "no.airsports.android.livetracking";
const OUT = param("out");
const env = { ...process.env, ANDROID_ADB_SERVER_PORT: String(param("adb-port")), ANDROID_SDK_ROOT: SDK, ANDROID_HOME: SDK };

// ---------------------------------------------------------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------------------------------------------------------
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const log = (message) => console.log(`[${new Date().toTimeString().slice(0, 8)}] ${message}`);

function run(command, args, options = {}) {
  const result = spawnSync(command, args, { env, encoding: "utf8", maxBuffer: 256 * 1024 * 1024, ...options });
  if (result.error) throw result.error;
  if (result.status !== 0 && !options.allowFailure) {
    throw new Error(`${command} ${args.join(" ")} failed (${result.status}): ${(result.stderr || result.stdout || "").slice(-1500)}`);
  }
  return result;
}
// adb with the server port fixed. Output goes to a pipe that is closed when adb exits (a started adb server never holds it).
const adb = (...args) => run(ADB, ["-s", SERIAL, ...args]).stdout;
const adbTry = (...args) => run(ADB, ["-s", SERIAL, ...args], { allowFailure: true }).stdout;
const shell = (command) => adb("shell", command);
const docker = (container, ...args) => run("docker", ["exec", container, ...args]);
const manage = (...args) => docker(param("container"), "python", "manage.py", ...args);

function deviceOnline() {
  const out = run(ADB, ["devices"], { allowFailure: true }).stdout || "";
  return new RegExp(`${SERIAL}\\s+device`).test(out);
}
function bootCompleted() {
  return (run(ADB, ["-s", SERIAL, "shell", "getprop", "sys.boot_completed"], { allowFailure: true }).stdout || "").trim() === "1";
}

// --- the screen: uiautomator dump, find by text, tap --------------------------------------------------------------------
function screenNodes() {
  adbTry("shell", "uiautomator", "dump", "/sdcard/ui.xml");
  const xml = adbTry("exec-out", "cat", "/sdcard/ui.xml");
  const nodes = [];
  for (const tag of xml.match(/<node [^>]*>/g) || []) {
    const attr = (name) => (tag.match(new RegExp(`${name}="([^"]*)"`)) || [, ""])[1].replace(/&#10;/g, "\n").replace(/&amp;/g, "&").replace(/&quot;/g, '"');
    const b = attr("bounds").match(/\[(\d+),(\d+)\]\[(\d+),(\d+)\]/);
    if (!b) continue;
    const [x1, y1, x2, y2] = b.slice(1).map(Number);
    nodes.push({ text: attr("text"), desc: attr("content-desc"), x1, y1, x2, y2, cx: (x1 + x2) / 2, cy: (y1 + y2) / 2 });
  }
  return nodes;
}
function findNode(label, nodes = screenNodes()) {
  const matches = (value) => (label instanceof RegExp ? label.test(value) : value === label);
  return nodes.find((n) => n.text && matches(n.text)) || nodes.find((n) => n.desc && matches(n.desc));
}
async function waitFor(label, seconds = 20) {
  const until = Date.now() + seconds * 1000;
  while (Date.now() < until) {
    const node = findNode(label);
    if (node) return node;
    await sleep(700);
  }
  return null;
}
const tapAt = (x, y) => adb("shell", "input", "tap", String(Math.round(x)), String(Math.round(y)));
async function tapText(label, { optional = false, seconds = 15 } = {}) {
  const node = await waitFor(label, optional ? 3 : seconds);
  if (!node) {
    if (optional) return false;
    shotTo("failed");
    die(`could not find "${label}" on the screen (screenshot: ${path.join(OUT, "shots/failed.png")})`);
  }
  tapAt(node.cx, node.cy);
  return true;
}
const swipe = (x1, y1, x2, y2, ms = 450) => adb("shell", "input", "swipe", String(x1), String(y1), String(x2), String(y2), String(ms));
const back = () => adb("shell", "input", "keyevent", "KEYCODE_BACK");
function shotTo(name) {
  mkdirSync(path.join(OUT, "shots"), { recursive: true });
  const file = path.join(OUT, "shots", `${name}.png`);
  const result = spawnSync(ADB, ["-s", SERIAL, "exec-out", "screencap", "-p"], { env, maxBuffer: 64 * 1024 * 1024 });
  writeFileSync(file, result.stdout);
  return file;
}

// ---------------------------------------------------------------------------------------------------------------------------
// up: emulator, app, account, device
// ---------------------------------------------------------------------------------------------------------------------------
function avdExists() {
  return existsSync(path.join(homedir(), ".android/avd", `${param("avd")}.avd`));
}
function ensureAvd() {
  if (avdExists()) return;
  log(`making the AVD ${param("avd")} (${param("device")}, 2 cores, 3 GB)`);
  const avdmanager = path.join(SDK, "cmdline-tools/latest/bin/avdmanager");
  run(avdmanager, ["create", "avd", "-n", param("avd"), "-k", param("image"), "-d", param("device")], {
    input: "no\n",
    env: { ...env, JAVA_HOME: param("java-home") },
  });
  const config = path.join(homedir(), ".android/avd", `${param("avd")}.avd/config.ini`);
  let text = readFileSync(config, "utf8");
  text = text.replace(/^hw\.ramSize=.*$/m, "hw.ramSize=3072").replace(/^hw\.cpu\.ncore=.*$/m, "hw.cpu.ncore=2");
  if (!/^hw\.cpu\.ncore=/m.test(text)) text += "\nhw.cpu.ncore=2\n";
  writeFileSync(config, text);
}
async function bootEmulator() {
  if (deviceOnline() && bootCompleted()) {
    log("the emulator is already running");
    return;
  }
  ensureAvd();
  run(ADB, ["start-server"], { allowFailure: true });
  const args = ["-avd", param("avd"), "-port", param("emulator-port"), "-no-audio", "-no-boot-anim", "-no-snapshot", "-gpu", "swiftshader_indirect"];
  if (!param("window")) args.push("-no-window");
  log("booting the emulator");
  const started = Date.now();
  const child = spawn(path.join(SDK, "emulator/emulator"), args, { env, detached: true, stdio: "ignore" });
  child.unref();
  const until = Date.now() + 240_000;
  while (Date.now() < until) {
    if (deviceOnline() && bootCompleted()) break;
    await sleep(2000);
  }
  if (!bootCompleted()) die("the emulator did not finish booting in 4 minutes");
  log(`booted in ${Math.round((Date.now() - started) / 1000)} s`);
}

function apkPath() {
  return param("apk") || path.join(param("app-repo"), "androidApp/build/outputs/apk/debug/androidApp-debug.apk");
}
function buildApk() {
  log("building the debug APK");
  const started = Date.now();
  run("./gradlew", [":androidApp:assembleDebug", "-q"], {
    cwd: param("app-repo"),
    env: { ...env, JAVA_HOME: param("java-home"), PATH: `${param("java-home")}/bin:${process.env.PATH}` },
    stdio: "inherit",
  });
  log(`built in ${Math.round((Date.now() - started) / 1000)} s`);
}
function installApk() {
  if (param("build")) buildApk();
  const apk = apkPath();
  if (!existsSync(apk)) die(`no APK at ${apk}: build it (--build) or give --apk`);
  log(`installing ${apk}`);
  adb("install", "-r", apk);
  adbTry("shell", "pm", "clear", PACKAGE); // a clean app: no track history, the first-start tour again (freshApp skips it)
  for (const permission of ["ACCESS_FINE_LOCATION", "ACCESS_COARSE_LOCATION"]) adbTry("shell", "pm", "grant", PACKAGE, `android.permission.${permission}`);
  adbTry("shell", "pm", "grant", PACKAGE, "android.permission.POST_NOTIFICATIONS");
}

/** The account's login (API token), fetched from the development-only command at run time; nothing is stored on this side. */
function accountToken() {
  const result = manage("tutorial_account", "--json", "--api-token", "--app-tracking");
  const data = JSON.parse(result.stdout.trim().split("\n").pop());
  if (!data.apiToken) die("tutorial_account printed no apiToken (is the site in development mode?)");
  return data;
}
function registerTrackingDevice() {
  // The site's own container cannot always log in to Traccar on a development machine; the processor's can. The account's
  // device must exist in Traccar for the live positions of the app to be accepted.
  const script = [
    "import os, django",
    "os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'live_tracking_map.settings')",
    "django.setup()",
    "from display.models import Person",
    "from display.utilities.traccar_factory import get_traccar_instance",
    `p = Person.objects.get(email=${JSON.stringify(param("owner"))})`,
    "get_traccar_instance().get_or_create_device(str(p), p.app_tracking_id)",
    "print('device ok')",
  ].join("\n");
  const result = run("docker", ["exec", "-w", "/src", param("processor-container"), "python", "-c", script], { allowFailure: true });
  if (!/device ok/.test(result.stdout || "")) log("WARNING: could not register the tracking device in Traccar: live positions will not be accepted");
}
function configureApp(token, email) {
  const config = JSON.stringify({
    apiBase: "http://localhost:8002/api/v1/",
    token,
    email,
    traccarUrl: `http://localhost:${param("traccar")}/`,
  });
  // The file lives in the debug app's private storage (run-as works for debuggable builds only). Written through stdin: not in a command line.
  const result = spawnSync(ADB, ["-s", SERIAL, "shell", `run-as ${PACKAGE} sh -c 'mkdir -p files && cat > files/debug-server.json'`], { env, input: config });
  if (result.status !== 0) die("could not write the debug server file into the app (is it a debug build?)");
  const port = new URL(param("site")).port || "80";
  adb("reverse", `tcp:${port}`, `tcp:${port}`);
  adb("reverse", `tcp:${param("traccar")}`, `tcp:${param("traccar")}`);
}

function cleanDevice() {
  const g = (...a) => adbTry("shell", ...a);
  g("settings", "put", "global", "window_animation_scale", "1");
  g("settings", "put", "global", "development_settings_enabled", "0"); // no "developer options" banners
  g("settings", "put", "system", "show_touches", "0");
  g("settings", "put", "system", "time_12_24", "24"); // the app shows 24-hour times; so does the status bar
  g("settings", "put", "system", "pointer_location", "0");
  g("settings", "put", "system", "screen_off_timeout", "2147483647");
  g("settings", "put", "global", "stay_on_while_plugged_in", "7");
  g("cmd", "uimode", "night", param("night") === "yes" ? "yes" : "no");
  g("cmd", "locale", "set-app-locales", PACKAGE, "--locales", "en-US"); // English whatever the phone says
  demoMode();
}
function demoMode() {
  const clock = param("clock") || new Date().toTimeString().slice(0, 5).replace(":", "");
  const demo = (...args) => adbTry("shell", "am", "broadcast", "-a", "com.android.systemui.demo", ...args);
  adbTry("shell", "settings", "put", "global", "sysui_demo_allowed", "1");
  demo("-e", "command", "enter");
  demo("-e", "command", "clock", "-e", "hhmm", clock);
  demo("-e", "command", "battery", "-e", "level", "100", "-e", "plugged", "false");
  demo("-e", "command", "network", "-e", "wifi", "show", "-e", "level", "4", "-e", "fully", "true");
  demo("-e", "command", "network", "-e", "mobile", "hide"); // the emulator's own "3G" cannot be restyled; Wi-Fi at full strength shows the signal
  demo("-e", "command", "notifications", "-e", "visible", "false");
}

async function up() {
  await bootEmulator();
  installApk();
  const account = accountToken();
  registerTrackingDevice();
  configureApp(account.apiToken, account.email);
  cleanDevice();
  log(`ready: the app is pointed at ${param("site")} and signed in as ${account.displayName}`);
}

// ---------------------------------------------------------------------------------------------------------------------------
// seed: flights for the account
// ---------------------------------------------------------------------------------------------------------------------------
let seededGpx = null;
function seed({ ahead, past = 2, gpx = false } = {}) {
  const args = ["tutorial_app_flights", "--owner", param("owner"), "--past", String(past), "--json"];
  if (param("task")) args.push("--task", param("task"));
  if (param("contest")) args.push("--contest", param("contest"));
  if (ahead !== undefined && ahead !== null) args.push("--ahead-minutes", String(ahead));
  if (gpx) args.push("--gpx", "/tmp/app-flight.gpx");
  const result = manage(...args);
  const data = JSON.parse(result.stdout.slice(result.stdout.search(/^\{$/m)));
  if (gpx) {
    seededGpx = path.join(tmpdir(), "app-flight.gpx");
    writeFileSync(seededGpx, docker(param("container"), "cat", "/tmp/app-flight.gpx").stdout);
  }
  log(`seeded: ${data.flights.map((f) => `#${f.number} ${f.kind} ${f.takeoff_time.slice(11, 16)}Z${f.score != null ? ` score ${f.score}` : ""}`).join(", ")}`);
  return data;
}

// ---------------------------------------------------------------------------------------------------------------------------
// GPS playback
// ---------------------------------------------------------------------------------------------------------------------------
function startFeeder(file, seconds = 600) {
  const child = spawn(process.execPath, [path.join(here, "feed-gpx.mjs"), file, "--until-seconds", String(seconds)], { env, stdio: "inherit" });
  return child;
}
function firstPointTime(file) {
  const m = readFileSync(file, "utf8").match(/<time>([^<]+)<\/time>/);
  return m ? Date.parse(m[1]) : Date.now();
}

// ---------------------------------------------------------------------------------------------------------------------------
// Recording
// ---------------------------------------------------------------------------------------------------------------------------
/** Records [seconds] of the screen while [during] runs; the clip is converted to H.264 MP4 at the device's resolution. */
async function record(name, seconds, during) {
  mkdirSync(path.join(OUT, "stills"), { recursive: true });
  demoMode();
  const remote = `/sdcard/${name}.mp4`;
  const raw = path.join(tmpdir(), `${name}-raw.mp4`);
  const recorder = spawn(ADB, ["-s", SERIAL, "shell", "screenrecord", "--bit-rate", "16000000", "--time-limit", String(seconds), remote], { env, stdio: "ignore" });
  const finished = new Promise((resolve) => recorder.on("exit", resolve));
  await sleep(1200); // screenrecord needs a moment before it takes frames
  const started = Date.now();
  await during();
  const left = seconds * 1000 - (Date.now() - started) - 1000;
  if (left > 0) await sleep(left);
  await finished;
  await sleep(800);
  adb("pull", remote, raw);
  adbTry("shell", "rm", remote);
  const mp4 = path.join(OUT, `${name}.mp4`);
  run("ffmpeg", ["-y", "-loglevel", "error", "-i", raw, "-c:v", "libx264", "-preset", "slow", "-crf", "18", "-pix_fmt", "yuv420p", "-r", "30", "-movflags", "+faststart", "-an", mp4]);
  rmSync(raw, { force: true });
  for (const old of readdirSync(path.join(OUT, "stills")).filter((f) => f.startsWith(name + "-"))) rmSync(path.join(OUT, "stills", old));
  const stills = Math.max(3, Math.min(5, Math.round(seconds / 3)));
  run("ffmpeg", ["-y", "-loglevel", "error", "-i", mp4, "-vf", `fps=${stills}/${seconds}`, "-frames:v", String(stills), path.join(OUT, "stills", `${name}-%02d.png`)]);
  const probe = run("ffprobe", ["-v", "error", "-show_entries", "stream=width,height,duration", "-of", "csv=p=0", mp4]).stdout.trim();
  log(`clip ${name}.mp4 (${probe})`);
}

async function freshApp(waitForText = /Hello, /) {
  adbTry("shell", "am", "force-stop", PACKAGE);
  adb("shell", "am", "start", "-n", `${PACKAGE}/.MainActivity`);
  // The first-start tour (shown once, over the Home screen) does not belong in a clip: skip it until Home is there
  const until = Date.now() + 45_000;
  while (Date.now() < until) {
    const nodes = screenNodes();
    if (findNode(waitForText, nodes)) break;
    const skip = findNode("Skip", nodes);
    if (skip) {
      tapAt(skip.cx, skip.cy);
      await sleep(1500);
    } else await sleep(700);
  }
  if (!findNode(waitForText)) {
    shotTo("failed");
    die(`the app's Home screen did not show ${waitForText} (see shots/failed.png)`);
  }
  await sleep(1500);
}

// ---------------------------------------------------------------------------------------------------------------------------
// Scenarios: what is seeded, and the clips, with a little real interaction each
// ---------------------------------------------------------------------------------------------------------------------------
const SCENARIOS = {
  // A flight is coming up: Home, the list of flights, the pre-flight checks
  home: {
    clips: ["home", "my-flights", "preflight"],
    async run(only) {
      seed({ ahead: 45, past: 2 });
      await freshApp();
      if (only("home"))
        await record("app-home", Number(param("seconds")) || 10, async () => {
          await sleep(2500);
          swipe(540, 1700, 540, 900, 700); // up: the flight card and the tiles
          await sleep(2500);
          swipe(540, 900, 540, 1700, 700);
          await sleep(1500);
        });
      if (only("my-flights")) {
        await freshApp();
        await record("app-my-flights", Number(param("seconds")) || 15, async () => {
          await sleep(1000);
          await tapText("My flights");
          await sleep(2500);
          await tapText("Past");
          await sleep(3000);
          swipe(540, 1700, 540, 900, 700);
          await sleep(2500);
        });
      }
      if (only("preflight")) {
        await freshApp();
        await record("app-preflight", Number(param("seconds")) || 10, async () => {
          await sleep(1500);
          await tapText("Pre-flight");
          await sleep(3500);
          swipe(540, 1700, 540, 1000, 700);
          await sleep(2500);
        });
      }
    },
  },
  // A flight is on: tracking, the gate countdown on the Timer page, and the end of the flight
  live: {
    clips: ["live-timer", "flight-recorded"],
    async run(only) {
      const data = seed({ ahead: -3, past: 1, gpx: true });
      await freshApp(/You will track|Tracking for/);
      // Start tracking (the round play button of the flight deck), dismiss the battery advice
      const hint = await waitFor("Tap play to share your position.", 15);
      if (!hint) die("the flight deck's play button is not there: is the flight on? (see shots)");
      tapAt(136, hint.cy - 40);
      await sleep(2500);
      await tapText("Later", { optional: true });
      const first = firstPointTime(seededGpx);
      const feeder = startFeeder(seededGpx, 400);
      log(`the track starts in ${Math.round((first - Date.now()) / 1000)} s; positions are played into the emulator`);
      await sleep(Math.max(0, first - Date.now()) + 1000);
      await tapText("Timer");
      await sleep(45_000); // the server needs positions before it knows the next gate
      if (only("live-timer"))
        await record("app-live-timer", Number(param("seconds")) || 14, async () => {
          await sleep(5000);
          const timer = findNode(/^\d\d:\d\d:\d\d$/);
          if (timer) tapAt(timer.cx, timer.cy); // touching the large timer swaps the two
          await sleep(4000);
          if (timer) tapAt(timer.cx, timer.cy);
        });
      if (only("flight-recorded"))
        await record("app-flight-recorded", Number(param("seconds")) || 15, async () => {
          await sleep(1500);
          tapAt(136, 1905); // the red stop button of the flight deck on the Timer page
          await tapText("Stop", { seconds: 10 }); // the confirmation's button
          await sleep(1500);
          shotTo("after-stop");
          await sleep(4000);
        });
      // The recorder's file ends a moment after the stop (the dialog with the score is not in it): keep the dialog as a still
      if (only("flight-recorded") && existsSync(path.join(OUT, "shots/after-stop.png")))
        copyFileSync(path.join(OUT, "shots/after-stop.png"), path.join(OUT, "stills/app-flight-recorded-end.png"));
      feeder.kill();
      adbTry("shell", "am", "force-stop", PACKAGE);
      void data;
    },
  },
};

async function clip(names) {
  const wanted = names.length ? names : Object.keys(SCENARIOS);
  for (const [scenario, definition] of Object.entries(SCENARIOS)) {
    const selected = wanted.includes(scenario) ? definition.clips : definition.clips.filter((c) => wanted.includes(c));
    if (!selected.length) continue;
    log(`scenario ${scenario}: ${selected.join(", ")}`);
    await definition.run((name) => selected.includes(name));
  }
  const known = new Set(Object.keys(SCENARIOS).flatMap((s) => [s, ...SCENARIOS[s].clips]));
  for (const name of wanted) if (!known.has(name)) die(`no scenario or clip called ${name}; they are ${[...known].join(", ")}`);
}

function sheet() {
  const dir = path.join(OUT, "stills");
  if (!existsSync(dir)) die("no stills yet: record clips first");
  const files = readdirSync(dir).filter((f) => f.endsWith(".png")).sort();
  const list = path.join(tmpdir(), "sheet.txt");
  writeFileSync(list, files.map((f) => `file '${path.join(dir, f)}'\nduration 1`).join("\n") + "\n");
  const columns = 6;
  const rows = Math.ceil(files.length / columns);
  const output = path.join(OUT, "contact-sheet.png");
  run("ffmpeg", ["-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", list, "-vf", `scale=360:-1,tile=${columns}x${rows}:padding=8:color=white`, "-frames:v", "1", output]);
  log(`contact sheet ${output} (${files.length} stills)`);
}

function down() {
  run(ADB, ["-s", SERIAL, "emu", "kill"], { allowFailure: true });
  const until = Date.now() + 30_000;
  const alive = () => (run("pgrep", ["-f", "qemu-system-x86_64"], { allowFailure: true }).stdout || "").trim().length > 0;
  while (alive() && Date.now() < until) spawnSync("sleep", ["1"]);
  run(ADB, ["kill-server"], { allowFailure: true });
  log(alive() ? "WARNING: an emulator process is still running" : "the emulator is shut down; no emulator process is left");
}

// ---------------------------------------------------------------------------------------------------------------------------
const command = positional[0];
mkdirSync(OUT, { recursive: true });
try {
  switch (command) {
    case "up":
      await up();
      break;
    case "seed":
      seed({ ahead: flags.ahead !== undefined ? Number(flags.ahead) : undefined, past: flags.past !== undefined ? Number(flags.past) : 2 });
      break;
    case "clip":
      await clip(positional.slice(1));
      break;
    case "sheet":
      sheet();
      break;
    case "down":
      down();
      break;
    case "all":
      await up();
      await clip([]);
      sheet();
      down();
      break;
    case "play": {
      const feeder = startFeeder(positional[1], 3600);
      await new Promise((resolve) => feeder.on("exit", resolve));
      break;
    }
    case "shot":
      console.log(shotTo(positional[1] || "shot"));
      break;
    case "tap":
      await tapText(positional[1]);
      break;
    default:
      console.log(readFileSync(fileURLToPath(import.meta.url), "utf8").split("\n").slice(1, 17).map((l) => l.replace(/^\/\/ ?/, "")).join("\n"));
      console.log("\nParameters:\n" + Object.entries(PARAMETERS).map(([k, [v, d]]) => `  --${k} (${v === "" ? "default: see text" : v})  ${d}`).join("\n"));
  }
} catch (error) {
  die(error.message);
}

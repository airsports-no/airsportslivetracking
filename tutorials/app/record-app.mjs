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
  organiser: [false, "fly-today: the account is the club's organiser, as in the first recordings (default: an ordinary pilot of the public club, tutorial_app_flights --as-pilot)"],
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
// Taps made while a clip is recorded are logged (seconds since the clip's start, x and y as fractions of the screen) and written beside the
// clip as <clip>.taps.json, for the ads' `taps` option: a ring drawn at each tap, since the viewer cannot see a finger
const SCREEN = { width: 1080, height: 2400 };
let tapLog = null;
const tapAt = (x, y, label = "") => {
  if (tapLog) tapLog.taps.push({ t: Number(((Date.now() - tapLog.started) / 1000).toFixed(2)), x: Number((x / SCREEN.width).toFixed(4)), y: Number((y / SCREEN.height).toFixed(4)), label });
  return adb("shell", "input", "tap", String(Math.round(x)), String(Math.round(y)));
};
async function tapText(label, { optional = false, seconds = 15 } = {}) {
  const node = await waitFor(label, optional ? 3 : seconds);
  if (!node) {
    if (optional) return false;
    shotTo("failed");
    die(`could not find "${label}" on the screen (screenshot: ${path.join(OUT, "shots/failed.png")})`);
  }
  tapAt(node.cx, node.cy, typeof label === "string" ? label : String(label));
  return true;
}
// The primary button of the web content (the indigo "Save declaration", rgb 66,42,213) found on a screenshot: its centre, or null. A swipe's fling
// differs from run to run, so nothing below a swipe is aimed at by a fixed position; the fields above the button are placed from it.
function findIndigoButton() {
  const png = spawnSync(ADB, ["-s", SERIAL, "exec-out", "screencap", "-p"], { env, maxBuffer: 64 * 1024 * 1024 }).stdout;
  const raw = spawnSync("ffmpeg", ["-v", "error", "-f", "image2pipe", "-i", "-", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], { input: png, maxBuffer: 64 * 1024 * 1024 }).stdout;
  const near = (y, x) => {
    const i = (y * SCREEN.width + x) * 3;
    return Math.abs(raw[i] - 66) < 24 && Math.abs(raw[i + 1] - 42) < 24 && Math.abs(raw[i + 2] - 213) < 24;
  };
  let first = -1;
  let last = -1;
  for (let y = 300; y < SCREEN.height - 60; y++) {
    if (near(y, 100) && near(y, 250) && near(y, 1000)) {
      if (first < 0) first = y;
      last = y;
    } else if (first >= 0) break;
  }
  return first < 0 ? null : { cy: Math.round((first + last) / 2), height: last - first };
}
const swipe = (x1, y1, x2, y2, ms = 450) => adb("shell", "input", "swipe", String(x1), String(y1), String(x2), String(y2), String(ms));
const back = () => adb("shell", "input", "keyevent", "KEYCODE_BACK");
// Back closes the keyboard only when it is up: with none, it leaves the page (2026-12-05: the keyboard of the declaration's number fields was
// sometimes already gone)
const keyboardShown = () => /mInputShown=true/.test(spawnSync(ADB, ["-s", SERIAL, "shell", "dumpsys", "input_method"], { env, encoding: "utf8", maxBuffer: 16 * 1024 * 1024 }).stdout ?? "");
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
function configureApp(account) {
  // The web views: the site's own address and the account's session cookies (nothing is stored on this side: both come from the
  // development-only command at run time), so that the app's web pages (booking, declaration, live map) open on the local site
  // as the tutorial account instead of the production login
  const cookies = [account.sessionCookie, account.csrfCookie].filter((c) => c && c.name && c.value).map((c) => ({ name: c.name, value: c.value }));
  const config = JSON.stringify({
    apiBase: `${param("site")}/api/v1/`,
    token: account.apiToken,
    email: account.email,
    traccarUrl: `http://localhost:${param("traccar")}/`,
    webBase: param("site"),
    cookies,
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
  configureApp(account);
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
  tapLog = { started, taps: [] };
  await during();
  const taps = tapLog.taps;
  tapLog = null;
  const left = seconds * 1000 - (Date.now() - started) - 1000;
  if (left > 0) await sleep(left);
  await finished;
  await sleep(800);
  adb("pull", remote, raw);
  adbTry("shell", "rm", remote);
  const mp4 = path.join(OUT, `${name}.mp4`);
  run("ffmpeg", ["-y", "-loglevel", "error", "-i", raw, "-c:v", "libx264", "-preset", "slow", "-crf", "18", "-pix_fmt", "yuv420p", "-r", "30", "-movflags", "+faststart", "-an", mp4]);
  rmSync(raw, { force: true });
  // t is on the recorder's clock from when the script started it (the file's own start is a little later: see the README, "Taps")
  writeFileSync(path.join(OUT, `${name}.taps.json`), JSON.stringify({ clip: name, screen: SCREEN, taps }, null, 2) + "\n");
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
    // A cold emulator can show "System UI isn't responding" over the app: answer Wait (the dialog covers what is tapped under it)
    const notResponding = findNode(/isn't responding/, nodes);
    const wait = notResponding && findNode("Wait", nodes);
    if (wait) {
      tapAt(wait.cx, wait.cy);
      await sleep(1500);
      continue;
    }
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
/** The emulator's position is far from Norway and the "Register today" list says how far each venue is: give the phone a position at
 *  the club (a few fixes while the app tracks, which also updates Google's last known position that the list reads), then stop. */
async function primeLocation(lon = 11.25, lat = 60.67) {
  await freshApp();
  const hint = await waitFor("Tap play to share your position.", 15);
  if (!hint) return;
  tapAt(136, hint.cy - 40);
  await sleep(2500);
  for (let i = 0; i < 4; i++) {
    adbTry("emu", "geo", "fix", String(lon), String(lat));
    await sleep(1000);
  }
  await tapText("Later", { optional: true });
  await sleep(500);
  tapAt(136, hint.cy - 40);
  await tapText("Stop", { seconds: 10 });
  await sleep(1000);
}
/** Open "Register today" and narrow the list to the club by its name, as a pilot would; the keyboard is put away again. */
async function openList(search = "Flying Club") {
  await tapText("Register today");
  await sleep(1500); // the list stands still for a moment before the search box is touched (the ad shows the tap)
  await tapText("Search contest, task or country");
  await sleep(800);
  adb("shell", "input", "text", search.replace(/ /g, "%s"));
  await sleep(1500);
  back();
  await sleep(1200);
}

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
  // (helper below)
  // A pilot finds a local club flight open today and books it: the native "Register today" list, then the site's booking page in the
  // app's web view (on the local site as the account, see the debug switch), and Home with the new flight and its flight order.
  // Seeds the club flight (tutorial_app_flights --open-club-flight: nothing is booked for the account) and, so that Home has no upcoming
  // flight before the booking, only flights that are over.
  "fly-today": {
    clips: ["open-today", "register"],
    async run(only) {
      const clubArguments = ["tutorial_app_flights", "--owner", param("owner"), "--open-club-flight", ...(param("organiser") ? [] : ["--as-pilot"]), "--json"];
      const club = JSON.parse(manage(...clubArguments).stdout.replace(/^[^{]*/, ""));
      log(`club flight: ${club.task.name} in ${club.contest.name} (task ${club.task.id})`);
      seed({ ahead: null, past: 1 });
      await primeLocation();
      if (only("open-today")) {
        await freshApp();
        await record("app-open-today", Number(param("seconds")) || 22, async () => {
          await sleep(2500);
          await openList();
          await sleep(5000);
        });
      }
      if (only("register")) {
        // Starting again: nothing booked (the first clip books nothing)
        manage(...clubArguments);
        await freshApp();
        await record("app-register", Number(param("seconds")) || 75, async () => {
          await sleep(1500);
          await openList();
          await sleep(1500);
          await tapText("Register a flight");
          await waitFor(/Book start time/, 40);
          await sleep(3000);
          swipe(1055, 1700, 1055, 800, 600); // down the form (from the margin: a swipe that starts on a field focuses it): what is already filled in, the time, the wind
          await sleep(3500);
          // The page's own button, at the foot of the form (the web content's accessibility tree does not list it: tapped by position,
          // the device being fixed at 1080x2400)
          tapAt(805, 2225, "Book start time");
          await waitFor(/Hello, /, 60);
          await sleep(3000);
          // The flight order: "being made", then "ready" (the Celery worker makes it)
          await waitFor(/Your flight order is ready/, 90);
          await sleep(1800); // the ready card stands still before the button is touched
          await tapText("Download flight order", { optional: true });
          await sleep(3500);
          shotTo("flight-order-tapped");
        });
      }
      adbTry("shell", "am", "force-stop", PACKAGE);
    },
  },
  // A pilot books a task that asks for a declaration (the club's contract navigation task, 2.A3) in the app: the native "Register today" list, the
  // booking page and then the declaration page, both in the app's web view on the local site as the account, and Home. ONE recording
  // (app-declare.mp4), a new file: app-register.mp4, the source of the sign-up tutorial's clip, is never overwritten.
  "declare-today": {
    clips: ["declare"],
    async run(only) {
      const clubArguments = ["tutorial_app_flights", "--owner", param("owner"), "--open-club-flight", "--as-pilot", "--task-type", "contract_navigation", "--json"];
      const club = JSON.parse(manage(...clubArguments).stdout.replace(/^[^{]*/, ""));
      log(`club flight: ${club.task.name} in ${club.contest.name} (task ${club.task.id})`);
      seed({ ahead: null, past: 1 });
      await primeLocation();
      if (only("declare")) {
        manage(...clubArguments);
        await freshApp();
        await record("app-declare", Number(param("seconds")) || 120, async () => {
          await sleep(1500);
          await openList();
          await sleep(1500);
          await tapText("Register a flight");
          await waitFor(/Book start time/, 40);
          await sleep(3000);
          swipe(1055, 1700, 1055, 800, 600);
          await sleep(3500);
          tapAt(805, 2225, "Book start time");
          // The declaration page of the booking (the web content's buttons are not in the accessibility tree: by position)
          await waitFor(/Your period T|Your declaration/, 60);
          await sleep(4500); // the page stands still: what is missing, until when it can be changed
          // The declaration page's buttons are not in the accessibility tree: by position (1080x2400, the page scrolled to its top; the
          // positions follow from the page as the seeded task lays it out, found with shots)
          // The lane after the middle point first, at the top of the page: a swipe's fling varies from run to run, so nothing is aimed at after one
          // (the page scrolled to its top: positions from shots, 2026-12-05). The lane before the middle point keeps its place above it.
          tapAt(260, 2013, "Add a point");
          await sleep(1300);
          tapAt(570, 2150, "TP 3"); // the list offers TP 1 to TP 5: TP 3 is the third button
          await sleep(1300);
          tapAt(570, 2213, "TP 4"); // TP 3 has left the list: TP 4 is the third button again, one row lower
          await sleep(1300);
          tapAt(260, 1599, "Add a point");
          await sleep(1300);
          tapAt(385, 1735, "TP 2");
          await sleep(1300);
          tapAt(200, 1798, "TP 1");
          await sleep(1300);
          // Down to the foot of the page in two swipes (the page ends there, so the fields lie at the same place whatever the fling did)
          swipe(1055, 1800, 1055, 900, 600);
          await sleep(1300);
          swipe(1055, 1800, 1055, 900, 600);
          await sleep(1500);
          const save = findIndigoButton();
          if (!save) die("the declaration's Save button is not on the screen (see shots)");
          tapAt(300, save.cy - 225, "minutes"); // the fields lie 225 px above the button
          await sleep(1000);
          adb("shell", "input", "text", "9");
          await sleep(900);
          adb("shell", "input", "keyevent", "KEYCODE_TAB"); // on to the seconds: the keyboard has scrolled the page, so its place is not aimed at
          await sleep(900);
          adb("shell", "input", "text", "0");
          await sleep(900);
          if (keyboardShown()) back();
          await sleep(1500);
          shotTo("declare-before-save");
          const saveNow = findIndigoButton();
          if (!saveNow) die("the declaration's Save button is not on the screen (see shots)");
          tapAt(540, saveNow.cy, "Save declaration");
          await sleep(25_000); // the flight order is made by the Celery worker: being made, then ready
          for (let i = 0; i < 3; i++) {
            swipe(1055, 1900, 1055, 900, 600);
            await sleep(900);
          }
          await sleep(2000);
          shotTo("declare-ready");
          tapAt(540, 2098, "Done"); // the page's own button, last on the page once the declaration is complete: the booking ends and the app shows Home
          await waitFor(/Hello, /, 30);
          await sleep(3500);
          shotTo("declare-home");
        });
      }
      adbTry("shell", "am", "force-stop", PACKAGE);
    },
  },
  // A pilot's whole flight in the app, in ONE recording (so that the status bar's clock is the same all through): the pre-flight check,
  // the press of the play button, tracking running with the timer counting to the first gate, and stop with its confirmation. The long
  // wait for the server to know the first gate is in the file; app/cuts/own-test-task-app.json cuts it out.
  "own-flight": {
    clips: ["own-flight"],
    async run(only) {
      const data = seed({ ahead: -3, past: 1, gpx: true });
      await freshApp(/You will track|Tracking for/);
      if (only("own-flight")) {
        let feeder = null;
        await record("app-own-flight", Number(param("seconds")) || 125, async () => {
          await sleep(1500);
          await tapText("Pre-flight");
          await sleep(3500);
          swipe(1055, 1700, 1055, 1000, 700);
          await sleep(2500);
          back();
          await sleep(2000);
          const hint = await waitFor("Tap play to share your position.", 15);
          if (!hint) die("the flight deck's play button is not there: is the flight on? (see shots)");
          await sleep(800);
          tapAt(136, hint.cy - 40, "play"); // the round play button of the flight deck
          await sleep(2500);
          await tapText("Later", { optional: true }); // the battery advice
          const first = firstPointTime(seededGpx);
          feeder = startFeeder(seededGpx, 400);
          log(`the track starts in ${Math.round((first - Date.now()) / 1000)} s; positions are played into the emulator`);
          await sleep(Math.max(0, first - Date.now()) + 1000);
          await tapText("Timer");
          await sleep(40_000); // the server needs positions before it knows the next gate
          await waitFor(/Next gate/, 30);
          await sleep(5000);
          tapAt(136, 1905, "stop"); // the red stop button of the flight deck on the Timer page
          await tapText("Stop", { seconds: 10 }); // the confirmation's button
          await sleep(4000);
        });
        feeder?.kill();
      }
      adbTry("shell", "am", "force-stop", PACKAGE);
      void data;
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

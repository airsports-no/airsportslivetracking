// Runs the site's own management commands for a tutorial script (backend(...)), and knows which account the tool is
// logged in as (account.email). Plain JavaScript that needs nothing but node, like capture.mjs, which replays steps with it
// (codegen --chapter), and the TypeScript runners (record, check), which import it.
//
// The command prefix is TUTORIAL_BACKEND_COMMAND (default: the development container's manage.py); the arguments are quoted
// for the shell, so a task name with spaces is passed as one argument.

import { spawn, spawnSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const DEFAULT_BACKEND_COMMAND = "docker exec tracker_daphne python manage.py";
const DEFAULT_LOGIN_COMMAND = "docker exec tracker_daphne python manage.py tutorial_account --json";
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const authFile = () => process.env.TUTORIAL_AUTH_FILE || path.join(ROOT, ".auth", "state.json");
const accountFile = () => path.join(path.dirname(authFile()), "account.json");

export const backendCommand = () => process.env.TUTORIAL_BACKEND_COMMAND?.trim() || DEFAULT_BACKEND_COMMAND;

const quote = (argument) => `'${String(argument).replaceAll("'", `'\\''`)}'`;

function run(commandLine, timeoutMs) {
  return new Promise((resolve, reject) => {
    const child = spawn(commandLine, { shell: true, stdio: ["ignore", "pipe", "pipe"] });
    let stdout = "";
    let stderr = "";
    const timer = setTimeout(() => {
      child.kill();
      reject(new Error(`timed out after ${timeoutMs / 1000} s`));
    }, timeoutMs);
    child.stdout.on("data", (chunk) => (stdout += chunk));
    child.stderr.on("data", (chunk) => (stderr += chunk));
    child.on("error", (error) => {
      clearTimeout(timer);
      reject(error);
    });
    child.on("close", (status) => {
      clearTimeout(timer);
      resolve({ status, stdout, stderr });
    });
  });
}

// Runs `<TUTORIAL_BACKEND_COMMAND> <command> <args...>`, waits for it, and returns what it printed: the parsed JSON when
// stdout is a JSON object or list (a command run with --json), else the text. Throws with what the command said when it fails.
export async function backend(command, args = [], options = {}) {
  const line = [backendCommand(), command, ...args.map(quote)].join(" ");
  const { status, stdout, stderr } = await run(line, options.timeoutMs ?? 300_000);
  if (status !== 0) {
    // Django's own message (CommandError) is the last lines of stderr; before it come log lines
    const said = stderr.trim().split("\n").filter(Boolean).slice(-4).join(" | ") || `exit code ${status}`;
    throw new Error(`backend("${command}") failed: ${said}\n  command: ${line}`);
  }
  const text = stdout.trim();
  if (text.startsWith("{") || text.startsWith("[")) {
    try {
      return JSON.parse(text);
    } catch {
      throw new Error(`backend("${command}") printed text that is not JSON: ${text.slice(0, 200)}`);
    }
  }
  return text;
}

// The account the tool is logged in as. autologin.ts writes it when it logs in (rememberAccount); a login by hand
// (npm run login) leaves "manual", and then TUTORIAL_ACCOUNT_EMAIL says who it is.
export function rememberAccount(info) {
  mkdirSync(path.dirname(accountFile()), { recursive: true });
  writeFileSync(accountFile(), JSON.stringify(info, null, 2));
}

// The site's id of the account the tool is logged in as (tutorial_account prints it as userId), for the clean-up that deletes only
// what that account created. A note written before the id was kept is renewed by running the login command once more.
export function accountUserId() {
  const info = existsSync(accountFile()) ? JSON.parse(readFileSync(accountFile(), "utf8")) : null;
  if (Number.isInteger(info?.userId)) return info.userId;
  const loginCommand = process.env.TUTORIAL_LOGIN_COMMAND?.trim() || DEFAULT_LOGIN_COMMAND;
  const login = spawnSync(loginCommand, { shell: true, encoding: "utf8", timeout: 120_000 });
  const text = (login.stdout ?? "").trim();
  if (login.status !== 0 || !text.includes("{")) return null;
  const result = JSON.parse(text.slice(text.indexOf("{")));
  if (!Number.isInteger(result.userId) || !result.email) return null;
  rememberAccount({ email: result.email, displayName: result.displayName, userId: result.userId });
  return result.userId;
}

export function account() {
  const given = process.env.TUTORIAL_ACCOUNT_EMAIL?.trim();
  if (given) return { email: given, displayName: given };
  let info = existsSync(accountFile()) ? JSON.parse(readFileSync(accountFile(), "utf8")) : null;
  if (!info) {
    // A login that was made before the tool kept this note: the same command that logs in tells who it is
    const loginCommand = process.env.TUTORIAL_LOGIN_COMMAND?.trim() || DEFAULT_LOGIN_COMMAND;
    const login = spawnSync(loginCommand, { shell: true, encoding: "utf8", timeout: 120_000 });
    const text = (login.stdout ?? "").trim();
    if (login.status === 0 && text.includes("{")) {
      const result = JSON.parse(text.slice(text.indexOf("{")));
      info = { email: result.email, displayName: result.displayName, userId: result.userId };
      rememberAccount(info);
    }
  }
  if (!info?.email) {
    throw new Error(
      "The tool does not know which account it is logged in as (a login by hand): set TUTORIAL_ACCOUNT_EMAIL in .env, " +
        "or run npm run login -- --auto",
    );
  }
  return info;
}

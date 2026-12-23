import { spawnSync } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { AUTH_FILE, settings } from "./config";
import { rememberAccount } from "../../windows/backend.mjs";

// Logs the tool in by itself, as the tutorials' own local account. The site is asked for a login session by running a
// command (TUTORIAL_LOGIN_COMMAND; by default the development container's `tutorial_account --json`), which prints
// a JSON object with the session cookie. This turns it into a Playwright storage state in .auth/state.json, the same
// file npm run login writes for a person who logs in by hand. The tool itself knows nothing about docker.

export const DEFAULT_LOGIN_COMMAND = "docker exec tracker_daphne python manage.py tutorial_account --json";

type Cookie = {
  name: string;
  value: string;
  path: string;
  expires: number;
  httpOnly: boolean;
  secure: boolean;
  sameSite: "Lax" | "Strict" | "None";
};
type LoginResult = { sessionCookie: Cookie; csrfCookie?: Cookie; email: string; displayName: string; userId?: number };

export const loginCommand = () => process.env.TUTORIAL_LOGIN_COMMAND?.trim() || DEFAULT_LOGIN_COMMAND;

// Automatic login is on unless TUTORIAL_AUTO_LOGIN=0 (it is also only ever done against a local site: the command makes a
// login for a development account)
export const autoLoginEnabled = () => !["0", "false", "off", "no"].includes((process.env.TUTORIAL_AUTO_LOGIN ?? "").trim().toLowerCase());

export const isLocalSite = () => ["localhost", "127.0.0.1"].includes(new URL(settings.baseUrl).hostname);

// Runs the login command and writes AUTH_FILE. Throws an Error saying what failed.
export function autoLogin(): { email: string; displayName: string } {
  const command = loginCommand();
  const run = spawnSync(command, { shell: true, encoding: "utf8", timeout: 120_000, maxBuffer: 10 * 1024 * 1024 });
  if (run.error || run.status !== 0) {
    const detail = run.error?.message ?? (run.stderr.trim().split("\n").filter(Boolean).slice(-3).join(" | ") || `exit code ${run.status}`);
    throw new Error(`the login command (${command}) failed: ${detail}`);
  }
  const output = run.stdout.trim();
  let result: LoginResult;
  try {
    // The command prints only the JSON object; tolerate a stray line before it all the same
    result = JSON.parse(output.startsWith("{") ? output : output.slice(output.indexOf("{")));
  } catch {
    throw new Error(`the login command (${command}) did not print JSON: ${output.slice(0, 200) || "(nothing)"}`);
  }
  if (!result.sessionCookie?.name || !result.sessionCookie?.value) {
    throw new Error(`the login command (${command}) printed no session cookie`);
  }
  const domain = new URL(settings.baseUrl).hostname;
  const cookies = [result.sessionCookie, result.csrfCookie]
    .filter((cookie): cookie is Cookie => Boolean(cookie?.name && cookie.value))
    .map((cookie) => ({
      name: cookie.name,
      value: cookie.value,
      domain,
      path: cookie.path || "/",
      expires: cookie.expires,
      httpOnly: cookie.httpOnly,
      secure: cookie.secure,
      sameSite: cookie.sameSite || "Lax",
    }));
  mkdirSync(path.dirname(AUTH_FILE), { recursive: true });
  writeFileSync(AUTH_FILE, JSON.stringify({ cookies, origins: [] }, null, 2));
  // Beside the session: whose it is, for scripts (account.email)
  rememberAccount({ email: result.email, displayName: result.displayName, userId: result.userId });
  return { email: result.email, displayName: result.displayName };
}

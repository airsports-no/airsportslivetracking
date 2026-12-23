import { existsSync, readdirSync } from "node:fs";
import { request } from "playwright";
import { AUTH_FILE, SCRIPTS_DIR, settings } from "./config";
import { autoLogin, autoLoginEnabled, isLocalSite, loginCommand } from "./autologin";

// Is the saved login accepted by the site? A saved login that has expired: the page shows "Log in" and the clean-up gets 401
async function loginProblem(): Promise<string | null> {
  const api = await request.newContext({ baseURL: settings.baseUrl, storageState: AUTH_FILE });
  try {
    const response = await api.get("/api/v1/editableroutes/", { maxRedirects: 0 });
    if ([401, 403].includes(response.status())) {
      return `The saved login (${AUTH_FILE}) is not valid on ${settings.baseUrl} any more (the site answers ${response.status()})`;
    }
  } finally {
    await api.dispose();
  }
  return null;
}

// Checks shared by npm run make and npm run check: is the site there and is there a saved login. Returns what is wrong
// (in a sentence that says what to do), or null. A login that is missing or has expired is made again by itself, once,
// when automatic login is on (see autologin.ts); a login that is still valid is never replaced, so a person who logged
// in by hand with npm run login stays logged in as themselves.
export async function siteProblem(): Promise<string | null> {
  try {
    const response = await fetch(settings.baseUrl, { signal: AbortSignal.timeout(8000), redirect: "manual" });
    if (response.status >= 500) return `The site ${settings.baseUrl} answers ${response.status}: is it running correctly?`;
  } catch (error) {
    const reason = error instanceof Error ? (error.cause as Error | undefined)?.message ?? error.message : String(error);
    return `Cannot reach the site ${settings.baseUrl} (${reason}): start it, or set TUTORIAL_BASE_URL in .env`;
  }
  const missing = !existsSync(AUTH_FILE);
  const problem = missing ? "There is no saved login (.auth/state.json)" : await loginProblem();
  if (!problem) return null;

  const manual = `run npm run login to log in by hand`;
  if (!autoLoginEnabled()) return `${problem}: ${manual}`;
  if (!isLocalSite()) return `${problem}, and automatic login is only done against the local site: ${manual}`;
  try {
    const who = autoLogin();
    const again = await loginProblem();
    if (again) {
      return `${problem}. Logged in again automatically as ${who.email}, but the site still refuses it: ${again}. Either ${manual}, or fix TUTORIAL_LOGIN_COMMAND`;
    }
    console.log(`Logged in automatically as ${who.displayName} <${who.email}> (${missing ? "there was no saved login" : "the saved login had expired"}).`);
    return null;
  } catch (error) {
    return `${problem}, and logging in automatically failed: ${error instanceof Error ? error.message : error}. Either ${manual}, or fix TUTORIAL_LOGIN_COMMAND in .env (TUTORIAL_AUTO_LOGIN=0 switches automatic login off)`;
  }
}

// The names of the tutorial scripts: scripts/<name>.ts, without the timing files (<name>.timing.ts)
export const scriptNames = () =>
  readdirSync(SCRIPTS_DIR)
    .filter((file) => file.endsWith(".ts") && !file.endsWith(".timing.ts"))
    .map((file) => file.replace(/\.ts$/, ""))
    .sort();

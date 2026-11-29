import { existsSync, readdirSync } from "node:fs";
import { request } from "playwright";
import { AUTH_FILE, SCRIPTS_DIR, settings } from "./config";

// Checks shared by npm run make and npm run check: is the site there and is there a saved login. Returns what is wrong
// (in a sentence that says what to do), or null.
export async function siteProblem(): Promise<string | null> {
  if (!existsSync(AUTH_FILE)) return "There is no saved login (.auth/state.json): run npm run login first";
  try {
    const response = await fetch(settings.baseUrl, { signal: AbortSignal.timeout(8000), redirect: "manual" });
    if (response.status >= 500) return `The site ${settings.baseUrl} answers ${response.status}: is it running correctly?`;
  } catch (error) {
    const reason = error instanceof Error ? (error.cause as Error | undefined)?.message ?? error.message : String(error);
    return `Cannot reach the site ${settings.baseUrl} (${reason}): start it, or set TUTORIAL_BASE_URL in .env`;
  }
  // A saved login that has expired: the page shows "Log in" and the clean-up gets 401
  const api = await request.newContext({ baseURL: settings.baseUrl, storageState: AUTH_FILE });
  try {
    const response = await api.get("/api/v1/editableroutes/", { maxRedirects: 0 });
    if ([401, 403].includes(response.status())) {
      return `The saved login (${AUTH_FILE}) is not valid on ${settings.baseUrl} any more (the site answers ${response.status()}): run npm run login`;
    }
  } finally {
    await api.dispose();
  }
  return null;
}

// The names of the tutorial scripts: scripts/<name>.ts, without the timing files (<name>.timing.ts)
export const scriptNames = () =>
  readdirSync(SCRIPTS_DIR)
    .filter((file) => file.endsWith(".ts") && !file.endsWith(".timing.ts"))
    .map((file) => file.replace(/\.ts$/, ""))
    .sort();

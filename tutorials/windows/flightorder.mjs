// flightOrder(page, taskId, contestantId, options): the flight order of one contestant of a task, made by the site and
// waited for, for the script helper of the same name (record, check and capture.mjs give it their own page). Plain
// JavaScript that needs nothing but Playwright's page, like backend.mjs.

import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";

export const FLIGHT_ORDER_TIMEOUT_MS = 180_000;
const POLL_MS = 2000;

// Where a contestant's flight order is downloaded (exactly one contestant: several give a zip). The address showPdf takes.
export const flightOrderPath = (taskId, contestantId) =>
  `/display/navigationtask/${taskId}/downloadflightorders/?contestant_pks=${contestantId}`;

// Asks the site to generate the flight order of the contestant (the "generate" button posts to the same address) unless it
// is complete already (`regenerate: true` makes it again), waits for the worker to finish it, and returns its path.
// Throws with the site's message when the generation fails, and after `timeoutMs` (three minutes: the worker makes it in
// ten to twenty seconds, so a timeout usually means no Celery worker is running). `saveTo` also saves the PDF there (a
// path relative to the folder the tool runs from, `tutorials/`), for `npm run pdf-grid`.
export async function flightOrder(page, taskId, contestantId, options = {}) {
  const base = `/display/api/navigationtask/${taskId}`;
  const status = async () => {
    const response = await page.request.get(`${base}/getflightordersstatus/`);
    if (!response.ok()) throw new Error(`Could not read the status of the flight orders: ${response.status()}`);
    return response.json();
  };
  const failed = (state) => {
    const message = state.generate_failed_flight_orders_map?.[contestantId];
    if (message) throw new Error(`The flight order failed: ${message}`);
  };
  const complete = (state) => state.completed_flight_orders_map?.[contestantId] === true;

  if (options.regenerate || !complete(await status())) {
    const csrf = (await page.context().cookies()).find((cookie) => cookie.name === "csrftoken")?.value ?? "";
    const posted = await page.request.post(`${base}/generateflightorders/?contestant_pks=${contestantId}`, {
      headers: { "X-CSRFToken": csrf, Referer: page.url() },
    });
    if (!posted.ok()) throw new Error(`Could not ask for the flight order: ${posted.status()}`);
    const deadline = Date.now() + (options.timeoutMs ?? FLIGHT_ORDER_TIMEOUT_MS);
    for (;;) {
      const state = await status();
      failed(state);
      if (complete(state)) break;
      if (Date.now() >= deadline) {
        throw new Error(
          `The flight order was not ready after ${Math.round((options.timeoutMs ?? FLIGHT_ORDER_TIMEOUT_MS) / 60000)} minutes (is the Celery worker running?)`,
        );
      }
      await page.waitForTimeout(POLL_MS);
    }
  }
  const downloadPath = flightOrderPath(taskId, contestantId);
  if (options.saveTo) {
    const response = await page.request.get(downloadPath);
    if (!response.ok()) throw new Error(`Could not download the flight order: ${response.status()}`);
    mkdirSync(path.dirname(path.resolve(options.saveTo)), { recursive: true });
    writeFileSync(options.saveTo, await response.body());
  }
  return downloadPath;
}

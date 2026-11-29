import type { Page } from "playwright";
import { defineTutorial } from "../src/runner/tutorial";

const ROUTE = "Task 2.A5 Unknown legs";
const CONTEST = "Starmoen Training Day";

// The route, as latitude and longitude near Hamar (computed, not guessed: see the notes beside each group).
//
// Backbone, in the order it is clicked: SP, TP1, TP2, TP3, TP4, X, FP. TP1 and TP3 become unknown-leg points, and the leg
// TP4 to X is a curve (clicked with "Add Curved Leg" on) that carries a third unknown-leg point, U. When U is put on the
// curve, X turns into its first extension waypoint and the real route runs on from U to FP.
// Legs 5.5 to 8 km, turns of 60 to 76 degrees: the editor does not warn about turns or short legs.
// Everything is below the toolbar and the banner at zoom 12 around VIEW (the map snaps to whole zoom levels).
const VIEW = [60.846, 11.396, 12] as const;
const ZOOM = VIEW[2];
const SP = [60.78, 11.14] as const;
const TP1 = [60.80148, 11.26126] as const;
const TP2 = [60.85523, 11.25161] as const;
const TP3 = [60.87671, 11.37315] as const;
const TP4 = [60.84489, 11.45093] as const;
const X = [60.83854, 11.59802] as const;
const FP = [60.8077, 11.5426] as const;
// The extension waypoints are on the continuation of the leg into the unknown-leg point (the great circle's final bearing
// there), 4 km from it. E1C is clicked 4 screen pixels beside that line: the editor puts it exactly on it.
const E1C = [60.81307, 11.3311] as const;
// E2 is first placed clearly off the line (35 degrees to the right of it) and then moved onto it.
const E2_WRONG = [60.86731, 11.44449] as const;
const E2 = [60.88893, 11.44268] as const;
// The unknown-leg point on the curve TP4 to X, in the middle of it
const U = [60.85642, 11.52511] as const;
// Hidden gates in the middle of the legs after the first two unknown-leg points, which the contestants' map leaves out (a
// hidden gate on a leg that IS drawn on today's flight order shows up there as "Secret n"; see the findings in the report)
const HG1 = [60.82835, 11.25644] as const;
const HG2 = [60.8608, 11.41206] as const;

// Where a point is on the screen at the zoom, in pixels (web mercator), for a drag
const pixels = (lat: number, lng: number, zoom: number): [number, number] => {
  const scale = 256 * 2 ** zoom;
  const sine = Math.sin((lat * Math.PI) / 180);
  return [(scale * (lng + 180)) / 360, scale * (0.5 - Math.log((1 + sine) / (1 - sine)) / (4 * Math.PI))];
};

// Makes the flight order of one contestant the way the website does (the "generate" button posts to the same address) and
// waits for the worker to finish it. Takes some ten to twenty seconds: hide it.
async function generateFlightOrder(page: Page, taskId: number, contestantId: number) {
  const csrf = (await page.context().cookies()).find((cookie) => cookie.name === "csrftoken")?.value ?? "";
  const base = `/display/api/navigationtask/${taskId}`;
  const posted = await page.request.post(`${base}/generateflightorders/?contestant_pks=${contestantId}`, {
    headers: { "X-CSRFToken": csrf, Referer: page.url() },
  });
  if (!posted.ok()) throw new Error(`Could not ask for the flight order: ${posted.status()}`);
  const deadline = Date.now() + 180_000;
  while (Date.now() < deadline) {
    const status = await (await page.request.get(`${base}/getflightordersstatus/`)).json();
    if (status.generate_failed_flight_orders_map?.[contestantId]) {
      throw new Error(`The flight order failed: ${status.generate_failed_flight_orders_map[contestantId]}`);
    }
    if (status.completed_flight_orders_map?.[contestantId] === true) return;
    await page.waitForTimeout(2000);
  }
  throw new Error("The flight order was not ready after three minutes (is the Celery worker running?)");
}

export default defineTutorial({
  title: "Task 2.A5 Navigation with unknown legs",
  subtitle: "Build the route, make the task, and see what the contestants get and what you see on the live map.",
  series: "Route creation",
  next: "",
  // What the tutorial creates, deleted before every recording so the replay does not find two of them. The fictional pilots
  // are not listed: tutorial_flights replaces its own pilots of a task by itself, and removes those of deleted tasks.
  cleanUp: {
    routes: [ROUTE],
    navigationTasks: [ROUTE],
    contest: CONTEST,
  },
  startUrl: "/routeeditor/create",
  async run() {
    await say(
      "This tutorial builds a route for task 2.A5, navigation with unknown legs. Then it makes the task and shows it on the live map.",
    );

    // ── Phase: Choose the task ──
    await chapter("Choose the task");
    await say("A new route starts with a question: what is this route for? Choose 2.A5, navigation with unknown legs.", {
      wait: false,
    });
    await page.getByRole("button", { name: /2\.A5 Navigation with unknown legs/ }).click();

    // ── Phase: The guide ──
    await chapter("The guide");
    await map.view(...VIEW);
    await say("The guide on the left lists what the route needs, one card for each step.", { wait: false });
    await highlight(page.locator('[data-step="route_waypoint"]'), { label: "The current step", durationMs: 3000 });
    await say("The banner over the map says what a click will do.", { wait: false });
    await highlight(page.getByTestId("map-mode-banner"), { label: "What a click does now", durationMs: 3000 });

    // ── Phase: Backbone ──
    await chapter("Backbone");
    await say(
      "First, the backbone: the route the contestants fly. Click the starting point, each turn point, and the finish point last.",
      { wait: false },
    );
    await map.click(...SP);
    await map.click(...TP1);
    await map.click(...TP2);
    await map.click(...TP3);
    await map.click(...TP4);
    await say("For a curved leg, tick Add Curved Leg before you click its end. The last leg will carry an unknown-leg point later.", {
      wait: false,
    });
    await page.getByRole("checkbox", { name: "Add Curved Leg" }).check();
    await map.click(...X);
    await page.getByRole("checkbox", { name: "Add Curved Leg" }).uncheck();
    await map.click(...FP);
    await say("When the backbone is complete, press Done, next step.", { wait: false });
    await page.locator('[data-step="route_waypoint"]').getByRole("button", { name: "Done, next step" }).click();

    // ── Phase: Unknown-leg points ──
    await chapter("Unknown-leg points");
    await say(
      "Now choose an unknown-leg point. Click a backbone waypoint that the contestants must find from a photo.",
      { wait: false },
    );
    await map.click(...TP1);
    await say(
      "Then place its extension waypoint. The contestants' line carries straight on through the point, so the extension must continue the leg without a bend.",
      { wait: false },
    );
    await overlay("The faint amber line is the leg carried straight on.\nClick close to it, and the waypoint lands exactly on it.", {
      title: "No bend",
      position: "top-right",
      durationMs: 6000,
    });
    camera("wide");
    await pause(3500);
    await map.click(...E1C);
    camera("auto");
    await say("The line now runs through the point without a change of direction, so nothing shows the contestants where it is.", {
      wait: false,
    });
    await pause(2500);
    await say("The extension waypoints are drawn on the contestants' map. The unknown leg itself is not.", { wait: false });
    await page.getByTestId("map-mode-banner").getByRole("button", { name: "Done, next step" }).click();

    // ── Phase: A bend gives the point away ──
    await chapter("A bend gives it away");
    await say(
      "Add a second unknown-leg point. This time I place the extension well off the line, to show what a bend does.",
      { wait: false },
    );
    await page.locator('[data-step="unknown_leg_point"]').getByRole("button", { name: "Add more" }).click();
    await map.click(...TP3);
    await map.click(...E2_WRONG);
    await say(
      "The point gets a red ring and the size of the bend. A bend shows the contestants where the point is.",
      { wait: false },
    );
    await highlight(page.locator('div[title^="Contestants can see where the line bends"]').first(), { label: "The line bends here", durationMs: 3500 });
    await say("The guide warns too. You can still save, but it is better to fix it.", { wait: false });
    await highlight(page.locator('[data-step="extension_waypoint"]').getByRole("alert"), { durationMs: 3500 });
    await page.getByTestId("map-mode-banner").getByRole("button", { name: "Done, next step" }).click();
    await say("Drag the extension waypoint back onto the continuation of the leg.", { wait: false });
    const from = pixels(...E2_WRONG, ZOOM);
    const to = pixels(...E2, ZOOM);
    await map.drag(
      [
        [0, 0, 0],
        [(to[0] - from[0]) / 2, (to[1] - from[1]) / 2, 400],
        [to[0] - from[0], to[1] - from[1], 400],
      ],
      { at: [...E2_WRONG], zoom: ZOOM },
    );
    await say("The ring and the warning are gone.", { wait: false });
    await pause(2500);

    // ── Phase: A point on a curve ──
    await chapter("A point on a curve");
    await say(
      "An unknown-leg point can lie on a curve. The last leg of this route is curved. Add one more point, and click the curve where it should be.",
      { wait: false },
    );
    await page.locator('[data-step="unknown_leg_point"]').getByRole("button", { name: "Add more" }).click();
    await map.click(...U);
    await say(
      "The curve is cut in two with its shape kept. The first part is the true leg to the point, and the second part is the extension.",
      { wait: false },
    );
    await pause(4000);
    await say("The line sweeps through the point with no change of direction at all.", { wait: false });
    await pause(2500);
    await page.getByTestId("map-mode-banner").getByRole("button", { name: "Done, next step" }).click();

    // ── Phase: Hidden gates ──
    await chapter("Hidden gates");
    await say(
      "To make the route harder, add hidden gates. Choose Hidden gate in the toolbar, then click a leg. They can lie on the legs after the unknown-leg points too.",
      { wait: false },
    );
    await page.getByRole("button", { name: "Hidden gate", exact: true }).click();
    await map.click(...HG1);
    await map.click(...HG2);
    await say("The tool stays on for more gates. Stop it with Escape, or with the stop button in the banner.", {
      wait: false,
    });
    await page.getByTestId("map-mode-banner").getByRole("button", { name: "Stop" }).click();
    await overlay("A hidden gate belongs to one leg.\nMoving a waypoint at either end of the leg removes it.\nUndo brings it back.", {
      title: "Remember",
      position: "top-right",
      durationMs: 5000,
    });
    await say("Hidden gates are not shown to the contestants, but passing them is checked.", { wait: false });

    // ── Phase: Save ──
    await chapter("Save the route");
    await say("Finally, give the route a name and save it.", { wait: false });
    await page.getByRole("textbox", { name: "Route Name" }).fill(ROUTE);
    await page.getByRole("button", { name: "Save Route" }).click();
    await page.waitForURL(/\/routeeditor\/edit\/\d+/);

    // ── Phase: Create the task ──
    await chapter("Create the task");
    await say(
      "A route becomes a task in the route list. Find the route, press Create task, and choose the task type.",
      { wait: false },
    );
    await page.getByRole("link", { name: "Back" }).click();
    await page.getByRole("searchbox", { name: "Search routes by name" }).fill(ROUTE);
    await page.getByRole("button", { name: "Create task" }).click();
    await page.getByRole("combobox", { name: "Task type Choose a task type" }).click();
    await page.getByRole("option", { name: "2.A5 Navigation with unknown legs", exact: true }).click();
    await say("Choose the contest, then name the task and set its times.", { wait: false });
    await page.getByRole("combobox", { name: /Contest/ }).click();
    await page.getByRole("option", { name: CONTEST }).click();
    await page.getByRole("textbox", { name: "Name" }).fill(ROUTE);
    // Early today: the generated flights must be in the past, and then they are over by the time the video is recorded
    await page.getByRole("textbox", { name: "Start time" }).fill(`${day(0)}T06:00`);
    await page.getByRole("textbox", { name: "Finish time" }).fill(`${day(0)}T18:00`);
    await say(
      "Display secrets is ticked. That lets the live map show the hidden gates and the unknown legs, to those who may see them.",
      { wait: false },
    );
    await highlight(page.getByRole("checkbox", { name: /Display secrets/ }), { durationMs: 3000 });
    await page.getByRole("button", { name: "Create navigation task" }).click();
    await say("The editor warns about the corridor width at the curve. Only the air navigation race uses a corridor, so continue.");
    await page.getByRole("button", { name: "Continue" }).click();
    await page.waitForURL(/\/mission-dashboard\/\d+\/task\/\d+/);

    // ── Hidden from the video: a field of fictional pilots, and the real flight order of the first ──
    await startHidden();
    const flown = await backend("tutorial_flights", [
      "--owner",
      account.email,
      "--task",
      ROUTE,
      "--contest",
      CONTEST,
      "--flights",
      "2",
      // "clean": the generator's random errors cannot be made on the points of a curved leg (see the findings in the report)
      "--recipe",
      "clean",
      "--json",
    ]);
    await generateFlightOrder(page, flown.task.id, flown.contestants[0].id);
    await endHidden();
    // ── Shown again ──

    // ── Phase: Flight order ──
    await chapter("Flight order");
    await say("Every contestant gets a flight order. This is the real one for the pilot we have just added to the task.", {
      wait: false,
    });
    // The whole page first, then zoomed in on the route: the map (without the page's margins) fills the width
    await showPdf(flown.contestants[0].flight_order_path, { pages: [4], width: "page" });
    await say("Page four is the navigation map. The contestants navigate by it during the flight.", { wait: false });
    await pause(1200);
    await zoomPdf(4, { y: 0.34, height: 0.28, x: 0.14, width: 0.7 });
    await say("The line passes each unknown-leg point without a bend, and goes on to its extension. Nothing shows where the points are.");
    await say("The legs that follow an unknown-leg point are left out, and the last point lies on the curve.");
    await pause(2500);
    await showPdf(flown.contestants[0].flight_order_path, { pages: [5], width: 0.62 });
    await say(
      "Next come the photos of the unknown-leg points, mixed in with decoy photos, so the contestants cannot tell which are real. The number on a photo is the course to fly from that point.",
      { wait: false },
    );
    await highlight(await pdfRegion(5, { x: 0.04, y: 0.05, width: 0.92, height: 0.27 }), {
      label: "Unknown-leg photos",
      durationMs: 7000,
    });
    await say("In photo management you can replace these satellite pictures with real aerial photos.");
    await pause(600);

    // ── Phase: Live map with the secrets ──
    await chapter("Live map");
    await startHidden();
    await page.goto(`${flown.replay_path}&speed=12`);
    await page.locator(".leaflet-container").waitFor();
    await endHidden();
    await say(
      "On the live map, replay shows the flight. This is what you, the organiser, see: the hidden gates, the unknown-leg points and the extension waypoints.",
      { wait: false },
    );
    await pause(9000);
    await say("Watch the aircraft fly the first leg, and cross the hidden gate on the leg after the first unknown-leg point.", {
      wait: false,
    });
    await pause(14000);

    // ── Phase: Live map without the secrets ──
    await chapter("Without the secrets");
    await say("Now turn the secret gates off in the map settings, and you see what the contestants and spectators see.", {
      wait: false,
    });
    await page.getByRole("button", { name: "Map settings" }).click();
    await page.getByRole("checkbox", { name: /^Secret gates/ }).uncheck();
    await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
    await pause(1000);
    await say(
      "The hidden gates are gone. So are the unknown-leg points and the real unknown legs. Only the route the contestants were given is left.",
      { wait: false },
    );
    await pause(11000);
    await overlay("Untick Display secrets when you make the task, and the public never receives the secret gates at all.", {
      title: "Remember",
      position: "bottom-right",
      durationMs: 5000,
    });
    await say("The route is ready, and so is the task.");
  },
});

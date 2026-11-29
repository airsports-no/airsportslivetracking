import type { Page } from "playwright";
import { defineTutorial } from "../src/runner/tutorial";

const ROUTE = "Task 2.A5 Unknown legs";
const CONTEST = "Starmoen Training Day";

// The route, as latitude and longitude near Hamar. Five backbone waypoints and the finish, legs of about 5 km and turns of
// 70 to 85 degrees (sharper turns make the editor warn). E1 and E2 are the extension waypoints of the two unknown-leg
// points (TP1 and TP3), HG1 and HG2 the middles of the legs after them. All of it is below the toolbar and the banner that
// cover the top of the map, at zoom 12 around VIEW. (The hidden gates are on the legs the contestants' map leaves out: a
// hidden gate on a leg that is drawn shows up on the flight order's map, see the findings in the report.)
const VIEW = [60.8225, 11.2811, 12] as const;
const SP = [60.8, 11.15] as const;
const TP1 = [60.7775, 11.2298] as const;
const TP2 = [60.8064, 11.3004] as const;
const TP3 = [60.8472, 11.2614] as const;
const TP4 = [60.8697, 11.3413] as const;
const FP = [60.8408, 11.4121] as const;
const E1 = [60.7503, 11.2621] as const;
const E2 = [60.8629, 11.2055] as const;
const HG1 = [60.792, 11.2651] as const;
const HG2 = [60.8584, 11.3014] as const;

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
    await say("The point turns amber. Select it, then click the map to place its extension waypoint.", { wait: false });
    await map.click(...TP1);
    await map.click(...E1);
    await say("The extension waypoints are drawn on the contestants' map. The unknown leg itself is not.", {
      wait: false,
    });
    await page.getByTestId("map-mode-banner").getByRole("button", { name: "Done, next step" }).click();
    await say("For a second unknown-leg point, open the guide again and add one more.", { wait: false });
    await page.getByRole("button", { name: "Task Wizard" }).click();
    await page.locator('[data-step="unknown_leg_point"]').getByRole("button", { name: "Add more" }).click();
    await map.click(...TP3);
    await map.click(...TP3);
    await map.click(...E2);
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
    // The route lies between 0.3 and 0.7 of the page's height, and a band as wide as the map is 0.37 of the page tall in a 16:9
    // window: the width is what makes the route fill the frame
    await zoomPdf(4, { y: 0.315, height: 0.37, x: 0.035, width: 0.93 });
    await say(
      "It shows the route up to each unknown-leg point, then its extension waypoints. The legs that follow an unknown-leg point are left out.",
    );
    // The map alone for a moment, without the caption over its lower edge
    await pause(2500);
    // Small enough for the photos to fit in the window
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
    // A still moment between the line and the hidden part: a line spoken right at the cut would be cut with it
    await pause(600);

    // ── Phase: Live map with the secrets ──
    await chapter("Live map");
    // The page loads and the replay starts in a part that is cut: the video does not show a blank page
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
    // Close the menu: it covers the ranking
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

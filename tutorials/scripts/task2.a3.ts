import { defineTutorial } from "../src/runner/tutorial";

const ROUTE = "Task 2.A3 Contract";
const CONTEST = "Starmoen Training Day";

// SP, MP and FP, and five free catalogue turn points between and around them, all below the toolbar and banner at zoom 12.
const VIEW = [60.8225, 11.2811, 12] as const;
const SP = [60.795, 11.14] as const;
const MP = [60.835, 11.285] as const;
const FP = [60.795, 11.43] as const;
const C1 = [60.87, 11.19] as const;
const C2 = [60.765, 11.215] as const;
const C3 = [60.872, 11.36] as const;
const C4 = [60.765, 11.355] as const;
const C5 = [60.805, 11.285] as const;

export default defineTutorial({
  title: "Task 2.A3 Contract navigation with time controls",
  subtitle: "Build the route, make the task, and see what the pilot declares, the flight order and the flight.",
  series: "Route creation",
  next: "",
  // What the tutorial creates, deleted before every recording. The fictional pilots are replaced by tutorial_flights itself.
  cleanUp: {
    routes: [ROUTE],
    navigationTasks: [ROUTE],
    contest: CONTEST,
  },
  startUrl: "/routeeditor/create",
  async run() {
    await say(
      "This tutorial makes a route for task 2.A3, contract navigation with time controls. Then it follows the task to a pilot's declaration, the flight order and the flight.",
    );

    // ── Phase: Choose the task ──
    await chapter("Choose the task");
    // Said before the click: the line that announces the choice is finished while the window is still there
    await say("A new route starts by asking what it is for.");
    await say("Choose 2.A3, contract navigation.", { wait: false });
    await page.getByRole("button", { name: /2\.A3 Contract navigation/ }).click();

    // ── Phase: The three points ──
    await chapter("The three points");
    await map.view(...VIEW);
    await say(
      "In this task the pilot picks the route, so yours is only three points: the start point, the middle point and the finish point.",
      { wait: false },
    );
    await highlight(page.locator('[data-step="route_waypoint"]'), { label: "Exactly three waypoints", durationMs: 3500 });
    await say("Click them in the order they are flown. The editor names them SP, MP and FP.", { wait: false });
    await map.click(...SP);
    await map.click(...MP);
    await map.click(...FP);
    await pause(1500);

    // ── Phase: Catalogue points ──
    await chapter("Catalogue points");
    await say(
      "Next comes the catalogue: free turn points the pilots may choose to fly. Place at least one. Here we place five.",
      { wait: false },
    );
    await map.click(...C1);
    await map.click(...C2);
    await map.click(...C3);
    await map.click(...C4);
    await map.click(...C5);
    await say("A pilot may fly any of them, before or after the middle point, but each only once.", { wait: false });
    await pause(2500);
    await page.getByTestId("map-mode-banner").getByRole("button", { name: "Done, next step" }).click();

    // ── Phase: Save ──
    await chapter("Save the route");
    await say("Give the route a name and save it.", { wait: false });
    await page.getByRole("textbox", { name: "Route Name" }).fill(ROUTE);
    await page.getByRole("button", { name: "Save Route" }).click();
    await page.waitForURL(/\/routeeditor\/edit\/\d+/);

    // ── Phase: Create the task ──
    await chapter("Create the task");
    await say("A route becomes a task in the route list. Find the route, and press Create task.", { wait: false });
    await page.getByRole("link", { name: "Back" }).click();
    await page.getByRole("searchbox", { name: "Search routes by name" }).fill(ROUTE);
    await page.getByRole("button", { name: "Create task" }).click();
    await say("Then choose the task type.", { wait: false });
    await page.getByRole("combobox", { name: "Task type Choose a task type" }).click();
    await page.getByRole("option", { name: "2.A3 Contract navigation with time controls", exact: true }).click();
    await say("Choose the contest.", { wait: false });
    await page.getByRole("combobox", { name: /Contest/ }).click();
    await page.getByRole("option", { name: CONTEST }).click();
    await say("Then name the task and set its times.", { wait: false });
    await page.getByRole("textbox", { name: "Name" }).fill(ROUTE);
    // Early today: the generated flights must be in the past
    await page.getByRole("textbox", { name: "Start time" }).fill(`${day(0)}T06:00`);
    await page.getByRole("textbox", { name: "Finish time" }).fill(`${day(0)}T18:00`);
    await say("The task gets the CIMA scorecard, and a box explains in words how it is scored.", { wait: false });
    await highlight(page.getByText("How this task is scored", { exact: true }), { durationMs: 4000 });
    await page.getByRole("button", { name: "Create navigation task" }).click();
    // The page is blank for a moment after the click: hide it
    await startHidden();
    await page.waitForURL(/\/mission-dashboard\/\d+\/task\/\d+/);

    // Still hidden: two fictional pilots, flown and scored, and the real flight order of the first
    // "clean": the pilot flies it perfectly, as the narration says of the flight (the default recipe gives errors in this task now)
    const flown = await backend("tutorial_flights", [
      "--owner", account.email, "--task", ROUTE, "--contest", CONTEST, "--flights", "2", "--recipe", "clean", "--json",
    ]);
    await flightOrder(flown.task.id, flown.contestants[0].id);
    await page.goto(`/mission-dashboard/${flown.contest.id}/task/${flown.task.id}`);
    await page.getByText("Contestants (2)").waitFor();
    await endHidden();

    // ── Phase: Contestants ──
    await chapter("Contestants");
    await say(
      "Now the task has contestants. You add them yourself, or the pilots book their own start. Two fictional pilots are added here.",
      { wait: false },
    );
    await highlight(page.getByRole("table"), { label: "One row for each contestant", durationMs: 4000 });
    await pause(5000);

    // ── Phase: The declaration ──
    await chapter("The declaration");
    await startHidden();
    await page.goto(`/declaration/${flown.contestants[0].id}`);
    await page.getByRole("heading", { name: "Your period T" }).waitFor();
    await endHidden();
    await say(
      "Before take-off the pilot declares a plan on this page, made for a phone. The declaration is required in this task.",
      { wait: false },
    );
    await pause(3500);
    const lanes = page.locator("section").filter({ has: page.getByRole("heading", { name: "Your turn points, in order" }) });
    await say(
      "The pilot taps the catalogue points to fly, in order, in two lanes: before the middle point and after it.",
      { wait: false },
    );
    // The taps are made while the line about tapping is spoken; the highlight and the line about the score follow
    await lanes.getByRole("button", { name: "Add a point" }).last().click();
    await pause(1200);
    // Tap one of the points offered (which ones are free depends on what the pilot declared; nothing is saved)
    await lanes.getByRole("group", { name: /^Points to add/ }).getByRole("button").first().click();
    await pause(2500);
    await lanes.getByRole("button", { name: "Add a point" }).last().click();
    await say("More points can earn more, but a declared point that is not flown takes one off.", { wait: false });
    await highlight(lanes, { label: "Chosen turn points", durationMs: 5000 });
    const period = page.locator("section").filter({ has: page.getByRole("heading", { name: "Your period T" }) });
    await say(
      "The pilot also chooses the period T. The middle point is flown T after the start point, and the finish point two T after it.",
      { wait: false },
    );
    await period.evaluate((el) => el.scrollIntoView({ block: "center" }));
    await highlight(period, { label: "Period T", durationMs: 5000 });
    // The save is not pressed (it would make the flight order again, and the one shown next is the one from the declaration as it
    // is): the button is shown where the pilot presses it
    await say("When the pilot presses Save, the flight order is made from the declaration. You can also edit it for a pilot.", {
      wait: false,
    });
    await highlight(page.getByRole("button", { name: /Save declaration/ }), { label: "The pilot saves here", durationMs: 4000 });
    await pause(3500);
    await pause(600);

    // ── Phase: Flight order ──
    // The 20 MB flight order takes a while to draw, and each showPdf is a blank pane until it has: load it hidden, so that
    // the line is not spoken over the declaration page and no grey pane shows where the PDF changes page
    await startHidden();
    await showPdf(flown.contestants[0].flight_order_path, { pages: [3], width: 0.62 });
    await endHidden();
    await chapter("Flight order");
    await say("This is the real flight order for the first pilot. It shows the declared route, so declarations come first.", {
      wait: false,
    });
    await highlight(await pdfRegion(3, { x: 0.04, y: 0.03, width: 0.66, height: 0.17 }), {
      label: "The declared points and gate times",
      durationMs: 5000,
    });
    await say(
      "The table lists the declared turn points with their leg times, and the times at SP, MP and FP that the pilot must hit.",
    );
    await pause(600);
    await startHidden();
    await showPdf(flown.contestants[0].flight_order_path, { pages: [4], width: "page" });
    await endHidden();
    await say("The map shows the pilot's own declared route, with the planned time at each point.", { wait: false });
    await pause(1500);
    await zoomPdf(4, { y: 0.295, height: 0.37, x: 0.035, width: 0.93 });
    await say("The pilot flies this route, and nothing else is on the map.");
    await pause(2500);

    // ── Phase: The flight ──
    await chapter("The flight");
    await startHidden();
    await page.goto(`${flown.replay_path}&speed=20`);
    await page.locator(".leaflet-container").waitFor();
    await endHidden();
    await say(
      "On the live map, replay shows the flight. Before anyone is selected, the map shows only the three points of the route, SP, MP and FP.",
      { wait: false },
    );
    await pause(6000);
    // A click while the replay runs happens about five seconds after its step starts (the page never stands still): the
    // line is started later in scripts/task2.a3.timing.ts so that the click and the route that appears fall inside it
    await say("Select the pilot, and the declared route is drawn, with the time the pilot should be at each point.", {
      wait: false,
    });
    await page.getByRole("list", { name: "Ranking" }).getByRole("button", { name: flown.contestants[0].name }).click();
    await pause(6000);
    await say("The log on the left lists the gates and the time error at each, in seconds.", { wait: false });
    await pause(22000);
    // Said when the aircraft is over the finish, not before
    await say("This pilot hit all three time gates exactly, and scores the full thousand.", { wait: false });
    await pause(9000);
    await say("That is task 2.A3, from route to flight.");
  },
});

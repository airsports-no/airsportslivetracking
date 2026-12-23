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
  description: [
    "Contract navigation with time controls (CIMA task 2.A3) lets each pilot plan their own flight. The organiser fixes " +
      "three points, the start, a middle point and the finish, and publishes a catalogue of free turn points. Each pilot " +
      "declares which of the free points they will fly, in what order and in how long, and is scored on keeping that " +
      "contract.",
    "This tutorial is for contest organisers, and useful for pilots who want to see what is expected of them. It builds " +
      "the route and the task in Air Sports Live Tracking, then follows one pilot: the declaration, the flight order " +
      "made from it, and the flight on the live map with its score.",
  ],
  learn: [
    "Build the route: the three fixed points and the free turn points",
    "Create the navigation task from the route",
    "See what a pilot declares, and where they do it",
    "Read the flight order made from the declaration",
    "Follow the declared route and the score on the live map",
  ],
  links: [
    { label: "Route editor", url: "/routeeditor/" },
    { label: "Task guide, 2.A3 contract navigation", url: "airsports.no/docs/11_CIMA_Task_Guide" },
    { label: "Register for a navigation task", url: "airsports.no/docs/16_Register_for_a_Navigation_Task" },
    { label: "The live map", url: "airsports.no/docs/15_Live_Map" },
  ],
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
      { aside: true },
    );

    // ── Phase: Choose the task ──
    await chapter("Choose the task");
    await say("A new route starts by asking what it is for.", { aside: true });
    await narrate("Choose {2.A3, contract navigation}.", async () => {
      await page.getByRole("button", { name: /2\.A3 Contract navigation/ }).click();
    });

    // ── Phase: The three points ──
    await chapter("The three points");
    await map.view(...VIEW);
    await narrate(
      "In this task the pilot picks the route, so yours is only {three points}: the start point, the middle point and the finish point.",
      async () => {
        await highlight(page.locator('[data-step="route_waypoint"]'), { label: "Exactly three waypoints", durationMs: 3500 });
      },
    );
    // The three clicks follow each other at the pace they were recorded, about as the names are said
    await narrate("{Click them} in the order they are flown. The editor names them SP, MP and FP.", async () => {
      await map.click(...SP);
      await map.click(...MP);
      await map.click(...FP);
    });

    // ── Phase: Catalogue points ──
    await chapter("Catalogue points");
    // The first point is placed a moment into the sentence, the next four follow at the pace they were recorded: the fifth about as
    // "five" is said
    await narrate(
      "Next comes the catalogue: free turn points the pilots may choose to fly. Place at least one. Here we place five.",
      async () => {
        await map.click(...C1);
        await map.click(...C2);
        await map.click(...C3);
        await map.click(...C4);
        await map.click(...C5);
      },
    );
    await say("A pilot may fly any of them, before or after the middle point, but each only once.", { aside: true });
    await page.getByTestId("map-mode-banner").getByRole("button", { name: "Done, next step" }).click();

    // ── Phase: Save ──
    await chapter("Save the route");
    await narrate("Give the route {a name}.", async () => {
      await page.getByRole("textbox", { name: "Route Name" }).fill(ROUTE);
    });
    await narrate("Then {save it}.", async () => {
      await page.getByRole("button", { name: "Save Route" }).click();
    });
    await page.waitForURL(/\/routeeditor\/edit\/\d+/);

    // ── Phase: Create the task ──
    await chapter("Create the task");
    // The route list takes a moment to appear after the click: it is seen as "the route list" is said
    await narrate("{A route becomes a task} in the route list.", async () => {
      await page.getByRole("link", { name: "Back" }).click();
    });
    await narrate("{Find the route}.", async () => {
      await page.getByRole("searchbox", { name: "Search routes by name" }).fill(ROUTE);
    });
    await narrate("Then {press Create task}.", async () => {
      await page.getByRole("button", { name: "Create task" }).click();
    });
    await narrate("Then {choose the task type}.", async () => {
      await page.getByRole("combobox", { name: "Task type Choose a task type" }).click();
      await page.getByRole("option", { name: "2.A3 Contract navigation with time controls", exact: true }).click();
    });
    await narrate("{Choose the contest}.", async () => {
      await page.getByRole("combobox", { name: /Contest/ }).click();
      await page.getByRole("option", { name: CONTEST }).click();
    });
    await narrate("Then {name the task}.", async () => {
      await page.getByRole("textbox", { name: "Name" }).fill(ROUTE);
    });
    await narrate("And {set its times}.", async () => {
      // Early today: the generated flights must be in the past
      await page.getByRole("textbox", { name: "Start time" }).fill(`${day(0)}T06:00`);
      await page.getByRole("textbox", { name: "Finish time" }).fill(`${day(0)}T18:00`);
    });
    await narrate("The task gets the {CIMA scorecard}, and a box explains in words how it is scored.", async () => {
      await highlight(page.getByText("How this task is scored", { exact: true }), { durationMs: 4000 });
    });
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
    await narrate(
      "Now the task has {contestants}. You add them yourself, or the pilots book their own start. Two fictional pilots are added here.",
      async () => {
        await highlight(page.getByRole("table"), { label: "One row for each contestant", durationMs: 4000 });
      },
    );

    // ── Phase: The declaration ──
    await chapter("The declaration");
    await startHidden();
    await page.goto(`/declaration/${flown.contestants[0].id}`);
    await page.getByRole("heading", { name: "Your period T" }).waitFor();
    await endHidden();
    await say(
      "Before take-off the pilot declares a plan on this page, made for a phone. The declaration is required in this task.",
      { aside: true },
    );
    const lanes = page.locator("section").filter({ has: page.getByRole("heading", { name: "Your turn points, in order" }) });
    await narrate(
      "The pilot {taps the catalogue points} to fly, in order, in two lanes: before the middle point and after it.",
      async () => {
        await lanes.getByRole("button", { name: "Add a point" }).last().click();
        // Tap one of the points offered (which ones are free depends on what the pilot declared; nothing is saved)
        await lanes.getByRole("group", { name: /^Points to add/ }).getByRole("button").first().click();
        await lanes.getByRole("button", { name: "Add a point" }).last().click();
      },
    );
    await narrate("More points can earn more, but a declared point that is not flown takes one off.", async () => {
      await highlight(lanes, { label: "Chosen turn points", durationMs: 5000 });
    });
    const period = page.locator("section").filter({ has: page.getByRole("heading", { name: "Your period T" }) });
    await narrate(
      "The pilot also chooses {the period T}. The middle point is flown T after the start point, and the finish point two T after it.",
      async () => {
        await period.evaluate((el) => el.scrollIntoView({ block: "center" }));
        await highlight(period, { label: "Period T", durationMs: 5000 });
      },
    );
    // The save is not pressed (it would make the flight order again, and the one shown next is the one from the declaration as it
    // is): the button is shown where the pilot presses it
    await narrate(
      "When the pilot presses {Save}, the flight order is made from the declaration. You can also edit it for a pilot.",
      async () => {
        await highlight(page.getByRole("button", { name: /Save declaration/ }), { label: "The pilot saves here", durationMs: 4000 });
      },
    );

    // ── Phase: Flight order ──
    // The 20 MB flight order takes a while to draw, and each showPdf is a blank pane until it has: load it hidden, so that
    // the line is not spoken over the declaration page and no grey pane shows where the PDF changes page
    await startHidden();
    await showPdf(flown.contestants[0].flight_order_path, { pages: [3], width: 0.62 });
    await endHidden();
    await chapter("Flight order");
    await say("This is the real flight order for the first pilot. It shows the declared route, so declarations come first.", {
      aside: true,
    });
    await narrate(
      "The {table} lists the declared turn points with their leg times, and the times at SP, MP and FP that the pilot must hit.",
      async () => {
        await highlight(await pdfRegion(3, { x: 0.04, y: 0.03, width: 0.66, height: 0.17 }), {
          label: "The declared points and gate times",
          durationMs: 5000,
        });
      },
    );
    await startHidden();
    await showPdf(flown.contestants[0].flight_order_path, { pages: [4], width: "page" });
    await endHidden();
    await narrate("The {map} shows the pilot's own declared route, with the planned time at each point.", async () => {
      await zoomPdf(4, { y: 0.295, height: 0.37, x: 0.035, width: 0.93 });
    });
    await say("The pilot flies this route, and nothing else is on the map.", { aside: true });

    // ── Phase: The flight ──
    await chapter("The flight");
    await startHidden();
    await page.goto(`${flown.replay_path}&speed=20`);
    await page.locator(".leaflet-container").waitFor();
    await endHidden();
    // The replay runs while these are said: the pauses keep it playing
    await say(
      "On the live map, replay shows the flight. Before anyone is selected, the map shows only the three points of the route, SP, MP and FP.",
      { wait: false, aside: true },
    );
    // The replay is footage: it runs for as long as the line before is said, then the click
    await pause(6000);
    await narrate(
      "{Select the pilot}, and the declared route is drawn, with the time the pilot should be at each point.",
      async () => {
        await page.getByRole("list", { name: "Ranking" }).getByRole("button", { name: flown.contestants[0].name }).click();
      },
    );
    await say("The log on the left lists the gates and the time error at each, in seconds.", { wait: false, aside: true });
    await pause(23500);
    // Said when the aircraft is over the finish, not before
    await say("This pilot hit all three time gates exactly, and scores the full thousand.", { wait: false, aside: true });
    await pause(9000);
    await say("That is task 2.A3, from route to flight.", { aside: true });
  },
});

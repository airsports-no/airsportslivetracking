import { defineTutorial } from "../src/runner/tutorial";

// Everything the video creates has a fictional name only this tutorial uses, and is in cleanUp
const ROUTE = "Starmoen Four-Way Route";
const CONTEST = "Four-Way Fly-In";
const PRECISION_TASK = "Four-way precision";
const ANR_TASK = "Four-way ANR";
const RACE_TASK = "Four-way race";
const CHALLENGE_TASK = "Four-way challenge";
// The corridor of the ANR task: one number for the whole route
const ANR_WIDTH = "0.5";

// A zigzag of four legs near Starmoen (the route of the other tutorials): the whole route fits one screen at zoom 12 around VIEW, below the toolbar.
const ZOOM = 12;
const VIEW = [60.8, 11.315, ZOOM] as const;
const SP = [60.765, 11.12] as const;
const TP1 = [60.813, 11.203] as const;
const TP2 = [60.7815, 11.315] as const;
const TP3 = [60.83, 11.398] as const;
const FP = [60.7985, 11.51] as const;
// The widths of the gates in nautical miles: all different. In the focus chapter the first turning point becomes wide and the last one narrow
const WIDTHS: [readonly [number, number], string][] = [
  [SP, "1"],
  [TP1, "0.6"],
  [TP2, "1.4"],
  [TP3, "0.8"],
  [FP, "1"],
];
const TP1_WIDER = "1.6";
const TP3_NARROW = "0.3";
// The gates are named WP 2, WP 3 and WP 4 by the editor. The generated pilot of the ANR and race tasks flies 600 m to the side of WP 3
// (outside a corridor of 0.5 NM, inside a gate of 1.4 NM); after the change a pilot flies 500 m to the side of WP 4, which is now 0.3 NM wide
const WIDE_AT_ANR_AND_RACE = ["--wide-gate", "WP 3", "--wide-metres", "600"];
const WIDE_AFTER_CHANGE = ["--wide-gate", "WP 4", "--wide-metres", "500"];

const pointWidth = () => page.locator("label", { hasText: "Width (NM)" }).locator("xpath=following-sibling::input");

export default defineTutorial({
  title: "One route, four tasks",
  subtitle: "Make precision, ANR, Air Sports Race and Air Sport Challenge tasks from one route, and see how gate widths set the corridor.",
  series: "Route creation",
  next: "Penalty and prohibited zones",
  description: [
    "A route in Air Sports Live Tracking is only the path: points, gates and zones. The rules come with the task you make from it, so one saved route can be used for " +
      "Precision, ANR, Air Sports Race and Air Sport Challenge. Precision scores the timing at every gate. ANR keeps the pilot inside a corridor of one fixed width. " +
      "Air Sports Race and Air Sport Challenge score both, and their corridor is as wide at each gate as that gate.",
    "This video is for organisers. It starts from one saved route near Starmoen, with gates of different widths, makes a task of each of the four types from it, and looks at each on " +
      "the live map with generated flights. It then changes two gate widths in the route editor, reloads the route into a task, and shows the corridor, and a flight that leaves it, change.",
    "In the race and the challenge a narrow gate is a difficulty for the pilots and a wide one gives room, and both are set with the same gate width field.",
  ],
  learn: [
    "Make tasks of four different types from one saved route",
    "Choose the corridor width and the corner style of an ANR task",
    "See what each task type scores on the live map",
    "Understand that for Air Sports Race and Air Sport Challenge the gate widths are the corridor",
    "Change gate widths in the route editor and preview the corridor there",
    "Reload the changed route into a task that has no contestants yet",
  ],
  links: [
    { label: "The route list", url: "/routeeditor/" },
    { label: "Route creation and task configuration", url: "airsports.no/docs/04_Route_Creation_and_Tasks" },
    { label: "Competition types and scorecards", url: "airsports.no/docs/07_Competition_Types_and_Scorecards" },
    { label: "The contest manager guide", url: "airsports.no/docs/03_Contest_Manager_Guide" },
    { label: "The live map", url: "airsports.no/docs/15_Live_Map" },
  ],
  cleanUp: {
    routes: [ROUTE],
    contests: [CONTEST],
  },
  startUrl: "/routeeditor/",
  async run() {
    // ── Hidden: the contest and the route of the video, so that the video starts with the route in the list ──
    await startHidden();
    await page.goto("/display/contest/create/");
    await page.getByRole("textbox", { name: "Name" }).fill(CONTEST);
    await page.locator("#id_start_time").fill(`${day(0)}T06:00`);
    await page.locator("#id_finish_time").fill(`${day(0)}T18:00`);
    await page.locator("#submit-id-submit").click();
    await page.waitForURL(/\/mission-dashboard\/\d+/);
    const contestId = Number(page.url().match(/mission-dashboard\/(\d+)/)![1]);
    await page.goto("/routeeditor/");
    await page.getByText("Create new route").click();
    await page.getByRole("button", { name: /^Precision/ }).click();
    await map.view(...VIEW);
    for (const point of [SP, TP1, TP2, TP3, FP]) await map.click(point[0], point[1]);
    await page.locator('[data-step="route_waypoint"]').getByRole("button", { name: "Done, next step" }).click();
    await page.getByRole("button", { name: "Select", exact: true }).click();
    for (const [point, width] of WIDTHS) {
      await map.click(point[0], point[1]);
      await pointWidth().fill(width);
      await page.locator('button[title="Close"]').click();
    }
    await page.getByRole("textbox", { name: "Route Name" }).fill(ROUTE);
    await page.getByRole("button", { name: "Settings", exact: true }).click();
    for (const label of ["Legacy precision navigation", "Legacy ANR corridor", "Legacy Air Sports Race", "Legacy Air Sport Challenge"]) {
      await page.getByLabel(label).check();
    }
    await page.getByRole("button", { name: "Save Route" }).click();
    await page.waitForURL(/\/routeeditor\/edit\/\d+/);
    await page.waitForTimeout(1500);

    // The route list with the search filled in, so that only this route is listed, and the pieces the later chapters use
    const search = async () => {
      await page.goto("/routeeditor/");
      await page.getByRole("searchbox", { name: "Search routes by name" }).fill(ROUTE);
      await page.getByRole("button", { name: "Create task" }).waitFor();
      await page.getByTestId("tags-Made for").waitFor();
      // The mouse stays away from the tile: over it the tile shows its overlay of the route
      await page.mouse.move(1750, 950);
      await page.waitForTimeout(800);
    };
    // The contest box lists every contest of the account, other videos' leftovers among them: the name is typed so that only this contest is listed
    const chooseContest = async () => {
      await page.getByRole("combobox", { name: /Contest/ }).click();
      await page.keyboard.insertText(CONTEST);
      await page.getByRole("option", { name: CONTEST }).click();
    };
    const taskIds: Record<string, number> = {};
    // Fills the name and the times of the last page of the dialog, presses Create, and waits for the task page
    const fillDetails = async (name: string) => {
      await page.getByRole("textbox", { name: "Name" }).fill(name);
      await page.getByRole("textbox", { name: "Start time" }).fill(`${day(0)}T06:00`);
      await page.getByRole("textbox", { name: "Finish time" }).fill(`${day(0)}T18:00`);
    };
    const create = async (type: string) => {
      await page.getByRole("button", { name: "Create navigation task" }).click();
      await page.waitForURL(/\/mission-dashboard\/\d+\/task\/\d+/);
      taskIds[type] = Number(page.url().match(/\/task\/(\d+)/)![1]);
    };
    // Generated pilots with scored flights for a task, and the replay of them on the live map
    const fly = async (task: string, args: string[], speed: number, extra: string = "") => {
      const flown = await backend("tutorial_flights", ["--owner", account.email, "--task", task, "--contest", CONTEST, "--flights", "2", ...args, "--json"]);
      await page.goto(`${flown.replay_path}&speed=${speed}${extra}`);
      await page.locator(".leaflet-container").waitFor();
      return flown;
    };
    await search();
    await endHidden();

    // ── Phase: One route ──
    await chapter("Introduction");
    await say("Here is one saved route in the route list. It is near Starmoen, with a start, three turning points and a finish.", { aside: true });
    await narrate("The tile says what the route is {made for}: precision, ANR, Air Sports Race and Air Sport Challenge.", async () => {
      await highlight(page.getByTestId("tags-Made for"), { durationMs: 5000 });
    });
    await say("Those are four different tasks, with different rules. This video makes all four from this one route, and shows what each asks of the pilot.", {
      aside: true,
    });

    // ── Phase: The route ──
    await chapter("The route");
    await narrate("First, a look at {the route} in the editor.", async () => {
      await highlight(page.getByRole("link", { name: "Edit route" }), { durationMs: 1800 });
    });
    await startHidden();
    await page.getByRole("link", { name: "Edit route" }).click();
    await page.waitForURL(/\/routeeditor\/edit\/\d+/);
    await page.getByRole("textbox", { name: "Route Name" }).waitFor();
    await map.view(...VIEW);
    await page.waitForTimeout(1500);
    await endHidden();
    await say("The circle round each point is the width of its gate. The gates are not all the same: some are narrow and some are wide.", { aside: true });
    await narrate("{Click a turning point} to see its settings.", async () => {
      await map.click(...TP1);
    });
    await narrate("This gate is {0.6 nautical miles} wide.", async () => {
      await highlight(pointWidth(), { durationMs: 3000 });
    });
    await narrate("{This one} is 1.4.", async () => {
      await page.locator('button[title="Close"]').click();
      await map.click(...TP2);
      await highlight(pointWidth(), { durationMs: 3000 });
    });
    await page.locator('button[title="Close"]').click();

    // ── Phase: Precision ──
    await startHidden();
    await search();
    await endHidden();
    await chapter("Precision");
    await narrate("Back in the list, press {Create task} to make a task from the route.", async () => {
      await page.getByRole("button", { name: "Create task" }).click();
    });
    await narrate("{Choose Precision} as the task type.", async () => {
      await page.getByRole("combobox", { name: "Task type Choose a task type" }).click();
      await page.getByRole("option", { name: "Precision", exact: true }).click();
    });
    await narrate("{Choose the contest} the task belongs to.", async () => {
      await chooseContest();
    });
    await narrate("Then {name the task}.", async () => {
      await page.getByRole("textbox", { name: "Name" }).fill(PRECISION_TASK);
    });
    await narrate("And {set its times}.", async () => {
      await page.getByRole("textbox", { name: "Start time" }).fill(`${day(0)}T06:00`);
      await page.getByRole("textbox", { name: "Finish time" }).fill(`${day(0)}T18:00`);
    });
    await narrate("The {scorecard} holds the rules, and Precision has one of its own.", async () => {
      await highlight(page.getByText("FAI Precision 2020", { exact: true }), { durationMs: 3000 });
    });
    await narrate("Then {press Create navigation task}.", async () => {
      await highlight(page.getByRole("button", { name: "Create navigation task" }), { durationMs: 1800 });
    });
    // The task page is white for a moment after the click: click, the flights and the live map are hidden
    await startHidden();
    await create("Precision");
    await fly(PRECISION_TASK, ["--recipe", "typical"], 45);
    await endHidden();
    await say(
      "The live map shows the gates, each a line as wide as the gate. The pilot is scored on the time at every one: three points for each second off, after two seconds of grace.",
      { wait: false, aside: true },
    );
    await pause(14000);
    await narrate("{The ranking} gives each pilot's penalty points. Fewest wins.", async () => {
      await highlight(page.getByRole("list", { name: "Ranking" }), { durationMs: 4000 });
    });
    await say("No corridor in this task. The gate widths only say how wide each gate line is.", { aside: true });

    // ── Phase: ANR ──
    await startHidden();
    await search();
    await endHidden();
    await chapter("ANR");
    await narrate("The same route again: {Create task}.", async () => {
      await page.getByRole("button", { name: "Create task" }).click();
    });
    await narrate("This time choose {ANR Corridor}.", async () => {
      await page.getByRole("combobox", { name: "Task type Choose a task type" }).click();
      await page.getByRole("option", { name: "ANR Corridor", exact: true }).click();
    });
    await narrate("{Choose the same contest}.", async () => {
      await chooseContest();
    });
    await narrate("ANR asks for {the corridor width}: one number, in nautical miles, for the whole route.", async () => {
      await page.getByLabel("Corridor width (NM)").fill(ANR_WIDTH);
    });
    await narrate("And whether the corners are {rounded}.", async () => {
      await page.getByLabel("Rounded corners").check();
    });
    await narrate("Then press {Next}.", async () => {
      await page.getByRole("button", { name: "Next" }).click();
    });
    await startHidden();
    await fillDetails(ANR_TASK);
    await endHidden();
    await narrate("The {scorecard} is the FAI ANR rules.", async () => {
      await highlight(page.getByText("FAI ANR 2022", { exact: true }), { durationMs: 3000 });
    });
    await startHidden();
    await create("ANR Corridor");
    await fly(ANR_TASK, ["--recipe", "wide", ...WIDE_AT_ANR_AND_RACE], 45);
    await endHidden();
    await say(
      "The corridor is half a nautical mile wide all the way, whatever the widths of the gates. Only the start and the finish are timed. A second outside the corridor, after five seconds of grace, costs three points.",
      { wait: false, aside: true },
    );
    await pause(14000);
    await narrate("The second pilot flew wide at the second turn and left the corridor. {The ranking} shows what it cost.", async () => {
      await highlight(page.getByRole("list", { name: "Ranking" }), { durationMs: 4000 });
    });

    // ── Phase: Air Sports Race ──
    await startHidden();
    await search();
    await endHidden();
    await chapter("Air Sports Race");
    await narrate("Now {Create task} a third time.", async () => {
      await page.getByRole("button", { name: "Create task" }).click();
    });
    await narrate("Choose {Air Sports Race}.", async () => {
      await page.getByRole("combobox", { name: "Task type Choose a task type" }).click();
      await page.getByRole("option", { name: "Air Sports Race", exact: true }).click();
    });
    await narrate("{The same contest}.", async () => {
      await chooseContest();
    });
    await narrate("There is {no corridor width} to give. Only the corners are asked about.", async () => {
      await highlight(page.getByLabel("Rounded corners"), { durationMs: 3500 });
    });
    await narrate("Choose {rounded} again, and press Next.", async () => {
      await page.getByLabel("Rounded corners").check();
      await page.getByRole("button", { name: "Next" }).click();
    });
    await startHidden();
    await fillDetails(RACE_TASK);
    await endHidden();
    await narrate("The {scorecard} is the Air Sports Race rules of 2025.", async () => {
      await highlight(page.getByText("Air Sports Race 2025 (Annex 9)", { exact: true }), { durationMs: 3000 });
    });
    await startHidden();
    await create("Air Sports Race");
    await fly(RACE_TASK, ["--recipe", "wide", ...WIDE_AT_ANR_AND_RACE], 45);
    await endHidden();
    await say(
      "Here the corridor is made from the gates. At each gate it is as wide as that gate, and between two gates it widens or narrows in a straight line.",
      { wait: false, aside: true },
    );
    await pause(11000);
    await say(
      "Every gate is timed, two points for each second off after two seconds of grace, and a second outside the corridor costs one point after five seconds.",
      { wait: false, aside: true },
    );
    await pause(8000);
    await narrate("The second pilot flew the same wide line as in the ANR task, but {here it stays inside}, because that gate is wide. Its points are timing.", async () => {
      await highlight(page.getByRole("list", { name: "Ranking" }), { durationMs: 4000 });
    });

    // ── Phase: Air Sport Challenge ──
    await startHidden();
    await search();
    await endHidden();
    await chapter("Air Sport Challenge");
    await narrate("The fourth task is {Air Sport Challenge}.", async () => {
      await page.getByRole("button", { name: "Create task" }).click();
      await page.getByRole("combobox", { name: "Task type Choose a task type" }).click();
      await page.getByRole("option", { name: "Air Sport Challenge", exact: true }).click();
    });
    await narrate("{The same contest}.", async () => {
      await chooseContest();
    });
    await narrate("It asks for the {same thing} as the race: only the corners.", async () => {
      await page.getByLabel("Rounded corners").check();
      await page.getByRole("button", { name: "Next" }).click();
    });
    await startHidden();
    await fillDetails(CHALLENGE_TASK);
    await endHidden();
    await narrate("Its {scorecard} is the Air Sport Challenge rules of 2025.", async () => {
      await highlight(page.getByText("Air Sport Challenge 2025 (Annex 9)", { exact: true }), { durationMs: 3000 });
    });
    await startHidden();
    await create("Air Sport Challenge");
    await page.goto(`/competition-map/${contestId}/${taskIds["Air Sport Challenge"]}`);
    await page.locator(".leaflet-container").waitFor();
    await page.waitForTimeout(3000);
    await endHidden();
    await say(
      "The route is built in the same way, and the corridor is the same. The default rules of the two have the same penalties, so what sets them apart is the competition each one stands for.",
      { aside: true },
    );
    await say("This task has no flights yet.", { aside: true });

    // ── Phase: Gate widths ──
    await chapter("Gate widths set the corridor");
    await say("So for the race and the challenge the gate widths are the corridor. Change a width, and the corridor changes.", { aside: true });
    await startHidden();
    await page.goto(`/mission-dashboard/${contestId}/task/${taskIds["Air Sport Challenge"]}`);
    await page.getByText("Manage", { exact: true }).waitFor();
    await page.waitForTimeout(800);
    await endHidden();
    await narrate("On the task page, open {the Manage menu}.", async () => {
      await page.getByText("Manage", { exact: true }).click();
    });
    await narrate("{Reload route} is here, and {Edit route} opens the route the task was made from.", async () => {
      await highlight(page.getByRole("button", { name: "Reload route" }), { durationMs: 2000 });
      await highlight(page.getByRole("link", { name: "Edit route" }), { durationMs: 2000 });
    });
    await startHidden();
    await page.getByRole("link", { name: "Edit route" }).click();
    await page.waitForURL(/\/routeeditor\/edit\/\d+/);
    await page.getByRole("textbox", { name: "Route Name" }).waitFor();
    await map.view(...VIEW);
    await page.waitForTimeout(1500);
    await endHidden();
    await narrate("In the settings, {Show Corridor} draws the corridor that the gate widths make, as a pale band along the route.", async () => {
      await page.getByRole("button", { name: "Settings", exact: true }).click();
      await page.getByLabel("Show Corridor").check();
    });
    await narrate("{Select the first turning point}, and make it wider.", async () => {
      await map.click(...TP1);
    });
    await narrate("Write {1.6 nautical miles}.", async () => {
      await pointWidth().fill(TP1_WIDER);
    });
    await narrate("{Select the last turning point}, and make it narrow.", async () => {
      await page.locator('button[title="Close"]').click();
      await map.click(...TP3);
    });
    await narrate("Write {0.3 nautical miles}.", async () => {
      await pointWidth().fill(TP3_NARROW);
    });
    await say("The corridor is wide at the first turn and narrow at the last. A narrow stretch is a difficulty for the pilots, and a wide one is room.", {
      aside: true,
    });
    await page.locator('button[title="Close"]').click();
    await say("The task keeps the route it was made with until you reload it.", { aside: true });
    await narrate("{Save the route}.", async () => {
      await page.getByRole("button", { name: "Save Route" }).click();
    });
    await page.waitForTimeout(1500);
    await startHidden();
    await page.goto(`/mission-dashboard/${contestId}/task/${taskIds["Air Sport Challenge"]}`);
    await page.getByText("Manage", { exact: true }).waitFor();
    await page.waitForTimeout(800);
    await endHidden();
    await narrate("Open {the Manage menu} again.", async () => {
      await page.getByText("Manage", { exact: true }).click();
    });
    await say("A task that already has contestants cannot reload its route: make a new task from the route instead.", { aside: true });
    await narrate("Press {Reload route}.", async () => {
      await page.getByRole("button", { name: "Reload route" }).click();
    });
    await page.getByText(/Route reloaded/).waitFor();
    await pause(2500);
    await startHidden();
    await page.goto(`/competition-map/${contestId}/${taskIds["Air Sport Challenge"]}`);
    await page.locator(".leaflet-container").waitFor();
    await page.waitForTimeout(3000);
    await endHidden();
    await narrate("The live map has {the new corridor}: wide at the first turn and narrow at the last.", async () => {
      await highlight(page.locator(".leaflet-container"), { durationMs: 3500 });
    });
    await startHidden();
    await fly(CHALLENGE_TASK, ["--recipe", "wide", ...WIDE_AFTER_CHANGE], 45);
    await endHidden();
    await say("Now two pilots fly it.", { wait: false, aside: true });
    await pause(8500);
    await say("The second flies to the side of the narrow gate, outside the corridor.", { wait: false, aside: true });
    await pause(4500);
    await narrate("{The ranking} shows what that costs: the corridor, and the narrow gate that was missed.", async () => {
      await highlight(page.getByRole("list", { name: "Ranking" }), { durationMs: 4000 });
    });

    // ── Phase: Close ──
    await chapter("One route, four tasks");
    await say("One route, kept once, and four tasks made from it. Precision looks at time at the gates, ANR at a corridor of one width, and the race and challenge at both.", {
      aside: true,
    });
    await say("For the race and the challenge, the gate widths are yours to set. Take-off and landing gates and zones come with the route into all four tasks.", { aside: true });
    await say("The next video draws penalty and prohibited zones on a route.", { aside: true });
  },
});

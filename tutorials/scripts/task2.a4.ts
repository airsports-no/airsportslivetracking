import { defineTutorial } from "../src/runner/tutorial";

const ROUTE = "Task 2.A4 Navigation over a known circuit";
const CONTEST = "Starmoen Training Day";

// The route near Starmoen: SP, WP 2, WP 3, FP, straight legs of 7 to 8 km. Turns of about 70 and 80 degrees (below 90: no
// procedure turn). Everything is below the toolbar and the banner at zoom 12 around VIEW, and the whole route fits one screen.
const VIEW = [60.79, 11.205, 12] as const;
const SP = [60.76, 11.1] as const;
const WP2 = [60.825, 11.16] as const;
const WP3 = [60.815, 11.31] as const;
const FP = [60.755, 11.3] as const;
type Pt = readonly [number, number];
// A point [f] of the way along the leg from a to b (the leg's length label covers the middle)
const along = (a: Pt, b: Pt, f: number): [number, number] => [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f];

// Two hidden gates, on the first and on the last leg
const H1 = along(SP, WP2, 0.35);
const H2 = along(WP3, FP, 0.65);
// The turn point the third pilot declares a time for, and how much later than the calculated time. The second pilot flies the
// same, a little over forty seconds late (so that the offset rounds to 40 s, not 39), without declaring anything.
const DECLARED = "WP 3";
const LATER = 40;
const LATE_FLOWN = "40s";

// The planned time of a gate of each contestant of the task (UTC, epoch ms), from the contestants' gate times
const gateTimes = async (contestId: number, taskId: number, gate: string): Promise<Record<number, number>> =>
  page.evaluate(
    async ([contest, task, name]) => {
      const response = await fetch(`/api/v1/contests/${contest}/navigationtasks/${task}/contestants/`);
      const contestants: any[] = await response.json();
      return Object.fromEntries(contestants.map((c) => [c.id, new Date(c.gate_times[name]).getTime()]));
    },
    [contestId, taskId, gate] as const,
  );

export default defineTutorial({
  title: "Task 2.A4 Navigation over a known circuit",
  subtitle: "Draw a circuit with hidden gates, make the task, and follow a declared time, the flight order and three flights.",
  series: "Route creation",
  next: "",
  description: [
    "Navigation over a known circuit (CIMA task 2.A4) gives the pilot the whole circuit beforehand. The start point, the turn " +
      "points and the finish are time gates, worth up to 180 points each, less one point for every second away from the time " +
      "worked out from the pilot's airspeed and the wind. Hidden gates on the legs are worth 100 each for being crossed. The " +
      "pilot may declare an own time for single turn points, which then replaces the calculated time at that point.",
    "This tutorial is for contest organisers, and useful for pilots who want to see what is expected of them. It draws the circuit " +
      "in the route editor of Air Sports Live Tracking with two hidden gates, makes the task, and shows a pilot's declared time " +
      "and the flight order. Three generated pilots then fly it: one perfectly, and two who fly the same late turn point, one " +
      "with a declared time and one without. The video shows what each of them scores and why.",
  ],
  learn: [
    "Draw a 2.A4 circuit with the route editor's guide",
    "Place hidden gates on the legs, and know what each one is worth",
    "Create the 2.A4 task with its CIMA scorecard",
    "See how a declared time at a turn point replaces the calculated one",
    "Read the flight order with the pilot's own times",
    "Follow the flights on the live map and understand each pilot's score",
  ],
  links: [
    { label: "Route editor", url: "/routeeditor/" },
    { label: "CIMA task guide, 2.A4 navigation over a known circuit", url: "airsports.no/docs/11_CIMA_Task_Guide" },
    { label: "Routes and tasks", url: "airsports.no/docs/04_Route_Creation_and_Tasks" },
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
      "This tutorial builds a route for task 2.A4, navigation over a known circuit. Then it makes the task, and follows it to three scored flights.",
      { aside: true },
    );

    // ── Choose the task ──
    await chapter("Choose the task");
    await say("A new route starts with a question: what is this route for?", { aside: true });
    await narrate("Choose {2.A4, navigation over a known circuit}.", async () => {
      await page.getByRole("button", { name: /^2\.A4 Navigation over a known circuit/ }).click();
    });
    await map.view(...VIEW);
    await narrate("The guide asks for {the route waypoints}: the start point first, turn points, and the finish point last.", async () => {
      await highlight(page.locator('[data-step="route_waypoint"]'), { label: "Step 1: the waypoints", durationMs: 3500 });
    });
    const evidence = page.locator("[data-step]", { hasText: "Timed turn points, hidden gates and photos" });
    await narrate(
      "Then for {something to score} between start and finish: timed turn points, hidden gates or observation photos.",
      async () => {
        await highlight(evidence, { label: "Step 2: what is scored", durationMs: 4500 });
      },
    );

    // ── The route ──
    await chapter("The route");
    await narrate("Click {the start point}.", async () => {
      await map.click(...SP);
    });
    await narrate("Then {the two turn points}.", async () => {
      await map.click(...WP2);
      await map.click(...WP3);
    });
    await narrate("And {the finish point}.", async () => {
      await map.click(...FP);
    });
    await say(
      "Gate widths and the other point settings are as for any precision route: the video A precision route goes through them.",
      { aside: true },
    );
    await narrate("{Done, next step} ends the step.", async () => {
      await page.locator('[data-step="route_waypoint"]').getByRole("button", { name: "Done, next step" }).click();
    });

    // ── Hidden gates ──
    await chapter("Hidden gates");
    await narrate("The turn points are timed, so {the second step} is already done.", async () => {
      await highlight(evidence, { durationMs: 3500 });
    });
    await narrate("Add hidden gates as well: choose {Hidden gate} in the toolbar.", async () => {
      await page.getByRole("button", { name: "Hidden gate", exact: true }).click();
    });
    await narrate("Click {the first leg}.", async () => {
      await map.click(...H1);
    });
    await narrate("Then {the last one}.", async () => {
      await map.click(...H2);
    });
    await page.keyboard.press("Escape");
    const timing = page.getByRole("checkbox", { name: "Timing Check" });
    await narrate("{Click the first hidden gate}.", async () => {
      await map.click(...H1);
    });
    await narrate(
      "In this task a hidden gate earns a hundred points for being crossed, not for its time: {untick Timing Check}.",
      async () => {
        await timing.uncheck();
      },
    );
    await page.locator('button[title="Close"]').click();
    await narrate("{Do the same} for the second one.", async () => {
      await map.click(...H2);
      await timing.uncheck();
    });
    await page.locator('button[title="Close"]').click();
    await say(
      "Each turn point, the start and the finish are time gates: a hundred and eighty points, less one for every second off. A perfect flight here is 920.",
      { aside: true },
    );
    await narrate("Give the route {a name}.", async () => {
      await page.getByRole("textbox", { name: "Route Name" }).fill(ROUTE);
    });
    await narrate("Then {save it}.", async () => {
      await page.getByRole("button", { name: "Save Route" }).click();
    });
    await page.waitForURL(/\/routeeditor\/edit\/\d+/);
    await page.waitForTimeout(1500);

    // ── Create the task ──
    await startHidden();
    await page.goto("/routeeditor/");
    await page.getByRole("searchbox", { name: "Search routes by name" }).fill(ROUTE);
    await page.getByRole("button", { name: "Create task" }).waitFor();
    await page.mouse.move(1750, 950);
    await page.waitForTimeout(800);
    await endHidden();
    await chapter("Create the task");
    await narrate("In the route list, press {Create task}.", async () => {
      await page.getByRole("button", { name: "Create task" }).click();
    });
    await narrate("{Choose 2.A4}.", async () => {
      await page.getByRole("combobox", { name: "Task type Choose a task type" }).click();
      await page.locator(".my-react-select__option").getByText("2.A4 Navigation over a known circuit", { exact: true }).click();
    });
    await narrate("{Choose the contest}.", async () => {
      await page.getByRole("combobox", { name: /Contest/ }).click();
      await page.getByRole("option", { name: CONTEST }).click();
    });
    await narrate("Give the task {a name and its times}.", async () => {
      await page.getByRole("textbox", { name: "Name" }).fill(ROUTE);
      // Early today: the generated flights must be in the past
      await page.getByRole("textbox", { name: "Start time" }).fill(`${day(0)}T06:00`);
      await page.getByRole("textbox", { name: "Finish time" }).fill(`${day(0)}T18:00`);
    });
    await narrate(
      "The task gets the {CIMA scorecard}. The best pilot gets a thousand, and every other pilot a share of that.",
      async () => {
        await highlight(page.getByText("How this task is scored", { exact: true }).locator("xpath=../.."), { durationMs: 4500 });
      },
    );
    await say(
      "The scorecard also has a speed term that rewards the fastest pilot. It is off until you give it a value.",
      { aside: true },
    );
    // A page load follows the click: hide it
    await narrate("Then {press Create navigation task}.", async () => {
      await highlight(page.getByRole("button", { name: "Create navigation task" }), { durationMs: 1500 });
    });
    // Out of the zoom on the button first, or the crossfade after the hidden part shows the next page zoomed in
    await camera("wide");
    // ── Hidden: the task page loads, three fictional pilots fly the task, and the flight order of the third is made ──
    await startHidden();
    await page.getByRole("button", { name: "Create navigation task" }).click();
    const proceed = page.getByRole("button", { name: "Continue" });
    if (await proceed.isVisible({ timeout: 3000 }).catch(() => false)) await proceed.click();
    await page.waitForURL(/\/mission-dashboard\/\d+\/task\/\d+/);
    // The first pilot flies perfectly. The second flies forty seconds late at WP 3 without declaring anything; the third declares
    // a time at WP 3 forty seconds after the calculated one and flies to it. Both are on time everywhere else. The live map draws
    // #1 red, #2 green, #3 blue: the pilot followed in the replay is the green one.
    const flown = await backend("tutorial_flights", [
      "--owner", account.email, "--task", ROUTE, "--contest", CONTEST, "--flights", "3",
      "--recipe", "paths", "--paths", `${DECLARED}:${LATE_FLOWN};${DECLARED}:0s`,
      "--declare-times", `3:${DECLARED}:${LATER}s`, "--json",
    ]);
    const contestId: number = flown.contest.id;
    const taskId: number = flown.task.id;
    const ids: number[] = flown.contestants.map((c: any) => c.id);
    const names: string[] = flown.contestants.map((c: any) => c.name);
    const foPath = await flightOrder(taskId, ids[2]);
    // Read the times for the replay now: after showPdf the page is not a page of the site
    const declaredGate = await gateTimes(contestId, taskId, DECLARED);
    const finish = await gateTimes(contestId, taskId, "Finish");
    await page.goto(`/declaration/${ids[2]}`);
    await page.getByRole("heading", { name: "Times", exact: true }).waitFor();
    await page.waitForTimeout(800);
    await endHidden();
    await camera("auto");

    // ── The declaration ──
    await chapter("The declaration");
    await say(
      "The declaration is optional in 2.A4. Every gate time is worked out from the pilot's airspeed and the wind.",
      { aside: true },
    );
    const times = page.locator(".card", { has: page.getByRole("heading", { name: "Times", exact: true }) });
    await narrate(
      "But a pilot who expects to be {later or earlier at a turn point} can declare an own time for it, in minutes and seconds after the start point.",
      async () => {
        await highlight(times, { label: "Times the pilot may declare", durationMs: 6000 });
      },
    );
    const wp3 = page.locator("fieldset", { has: page.getByTestId(`clock-${DECLARED}`) });
    await narrate(
      "The third pilot declared {WP 3} forty seconds later than the calculated time. That time replaces the calculated one.",
      async () => {
        await highlight(wp3, { label: "Declared", durationMs: 5000 });
      },
    );
    await say(
      "Points left empty keep their calculated times, the finish too. The pilot must make up the forty seconds on the last leg.",
      { aside: true },
    );
    await narrate("The pilot {saves} on this page, made for a phone, until take-off. You can also enter it for the pilot.", async () => {
      await highlight(page.getByRole("button", { name: /Save declaration/ }), { durationMs: 3500 });
    });

    // ── Flight order ──
    // The flight order takes a while to draw: each page is loaded hidden
    await startHidden();
    await showPdf(foPath, { pages: [3], width: 0.62 });
    await endHidden();
    await chapter("Flight order");
    await narrate("The pilot's {flight order} has the declared time at WP 3, and a longer leg time to it.", async () => {
      await highlight(await pdfRegion(3, { x: 0.04, y: 0.03, width: 0.64, height: 0.12 }), {
        label: "WP 3 at the declared time",
        durationMs: 5000,
      });
    });
    await startHidden();
    await showPdf(foPath, { pages: [4], width: "page" });
    await endHidden();
    await narrate("The {map} draws the circuit with the gate times.", async () => {
      await zoomPdf(4, { y: 0.33, height: 0.32, x: 0.2, width: 0.62 });
    });
    await say("The hidden gates are not on it. The pilot finds them by keeping to the line.", { aside: true });

    // ── Three flights ──
    // The replay follows the second pilot (green) from 35 s before the moment it passed WP 3, forty seconds after its time there
    const start = new Date(declaredGate[ids[1]] + 5 * 1000).toISOString();
    await startHidden();
    await page.goto(
      `/competition-map/${contestId}/${taskId}?mode=playback&autoplay=true&speed=8&time=${encodeURIComponent(start)}&contestant=${ids[1]}`,
    );
    await page.locator(".leaflet-container").waitFor();
    // One zoom step in (the map follows the selected pilot): the gate notice at WP 3 reads clearly
    await page.locator(".leaflet-container").focus();
    await page.keyboard.press("Equal");
    await page.waitForTimeout(1500);
    await endHidden();
    await chapter("Three flights");
    await camera("wide");
    await say("On the live map, replay shows the flights. Here the second pilot, in green, comes up to WP 3.", {
      wait: false,
      aside: true,
    });
    await pause(7000);
    await say("This pilot declared nothing, and passes WP 3 forty seconds after the calculated time.", {
      wait: false,
      aside: true,
    });
    await pause(8500);
    await camera("auto");

    // ── The result ──
    const after = new Date(Math.max(...Object.values(finish)) + 2 * 60 * 1000).toISOString();
    await startHidden();
    // The last pilot to land (the third) first: selecting a pilot limits the replay clock to that pilot's flight, and selecting
    // another one afterwards keeps that limit, so a pilot who finished later would show an unfinished log
    await page.goto(`/competition-map/${contestId}/${taskId}?mode=playback&speed=8&time=${encodeURIComponent(after)}`);
    await page.locator(".leaflet-container").waitFor();
    await page.getByRole("list", { name: "Ranking" }).getByRole("button", { name: new RegExp(names[2]) }).click();
    await page.getByRole("columnheader", { name: "Required" }).waitFor();
    await page.getByText(/Downloading data/).waitFor({ state: "hidden", timeout: 60000 });
    await page.waitForTimeout(1500);
    await endHidden();
    await chapter("The result");
    const gates = page.locator("table", { has: page.getByRole("columnheader", { name: "Required" }) });
    await narrate("The {third pilot} is on time at every gate.", async () => {
      await highlight(gates, { durationMs: 4000 });
    });
    await narrate("At {WP 3} the required time is the declared one, so the forty seconds cost nothing.", async () => {
      await highlight(gates.locator("tr", { hasText: DECLARED }), { durationMs: 4500 });
    });
    await narrate("That is {920 of 920 raw points}, and the full thousand.", async () => {
      await highlight(page.getByText(/of best 920/).locator("xpath=.."), { durationMs: 4000 });
    });
    await narrate("Now {the second pilot}, who flew the same way without declaring.", async () => {
      await page.getByRole("tab", { name: "Ranking", exact: true }).click();
      await page.getByRole("list", { name: "Ranking" }).getByRole("button", { name: new RegExp(names[1]) }).click();
    });
    await narrate("{Forty seconds late} at WP 3 against the calculated time: forty points off.", async () => {
      await highlight(gates.locator("tr", { hasText: DECLARED }), { durationMs: 4500 });
    });
    await narrate("That leaves {880 of 920}, and a score of 957.", async () => {
      await highlight(page.getByText(/of best 920/).locator("xpath=.."), { durationMs: 4000 });
    });
    await narrate("In the {ranking}, the first pilot and the third both have the full thousand.", async () => {
      await page.getByRole("tab", { name: "Ranking", exact: true }).click();
      await highlight(page.getByRole("list", { name: "Ranking" }), { durationMs: 4000 });
    });
    await say(
      "That is task 2.A4: a circuit known in advance, time gates from the airspeed and the wind, and hidden gates that check the line.",
      { aside: true },
    );
  },
});

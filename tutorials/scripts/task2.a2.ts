import { defineTutorial } from "../src/runner/tutorial";

const ROUTE = "Task 2.A2 Precision navigation";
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

// One hidden gate on each leg. Each is worth Emax (180) for being crossed and is a time gate as well: a perfect flight is 540 raw.
const H1 = along(SP, WP2, 0.35);
const H2 = along(WP2, WP3, 0.65);
const H3 = along(WP3, FP, 0.35);
// The editor names hidden gates by their place in the route when they are placed
const LATE_GATE = "Secret 5"; // on the second leg
const MISSED_GATE = "Secret 6"; // on the last leg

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
  title: "Task 2.A2 Precision navigation",
  subtitle: "Draw a route with hidden gates, make the task, and follow the declaration, the flight order and three flights.",
  series: "Route creation",
  next: "",
  description: [
    "Precision navigation (CIMA task 2.A2) asks the pilot to declare, before take-off, when they will be over each visible turn " +
      "point and the finish, and then to fly every leg at a steady speed. Hidden gates on the legs are scored twice: 180 points for " +
      "crossing each one, and a time check against a time the system works out between the pilot's own declared times. A pilot " +
      "who keeps to the line but not to an even speed loses points at the hidden gates.",
    "This tutorial is for contest organisers, and useful for pilots who want to see what is expected of them. It draws the route " +
      "in the route editor of Air Sports Live Tracking with three hidden gates, makes the task, and shows the pilot's declaration " +
      "and the flight order. Three generated pilots then fly it: one perfectly, one who leaves the line at a hidden gate and one " +
      "who is late at a hidden gate but on time at the turn points, and the video shows what each of them scores and why.",
  ],
  learn: [
    "Draw a 2.A2 route with the route editor's guide",
    "Place hidden gates on the legs, and know what each one is worth",
    "Create the 2.A2 task with its CIMA scorecard",
    "See what the pilot declares, and how the hidden gates get their times",
    "Read the flight order made from the declaration",
    "Follow the flights on the live map and understand each pilot's score",
  ],
  links: [
    { label: "Route editor", url: "/routeeditor/" },
    { label: "CIMA task guide, 2.A2 precision navigation", url: "airsports.no/docs/11_CIMA_Task_Guide" },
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
      "This tutorial builds a route for task 2.A2, precision navigation. Then it makes the task, and follows it to three scored flights.",
      { aside: true },
    );

    // ── Choose the task ──
    await chapter("Choose the task");
    await say("A new route starts with a question: what is this route for?", { aside: true });
    await narrate("Choose {2.A2, precision navigation}.", async () => {
      await page.getByRole("button", { name: /^2\.A2 Precision navigation/ }).click();
    });
    await map.view(...VIEW);
    await narrate("The guide asks for {the route waypoints}: the start point first, turn points, and the finish point last.", async () => {
      await highlight(page.locator('[data-step="route_waypoint"]'), { label: "Step 1: the waypoints", durationMs: 3500 });
    });
    await narrate("And {at least one hidden gate}. This task is scored on them, so a route without one is not offered for it.", async () => {
      await highlight(page.locator('[data-step="hidden_gate"]'), { label: "Step 2: hidden gates", durationMs: 4500 });
    });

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
    await narrate("Choose {Hidden gate} in the toolbar.", async () => {
      await page.getByRole("button", { name: "Hidden gate", exact: true }).click();
    });
    await narrate("Click {the first leg}.", async () => {
      await map.click(...H1);
    });
    await narrate("Then {the second leg}.", async () => {
      await map.click(...H2);
    });
    await narrate("And {the last one}.", async () => {
      await map.click(...H3);
    });
    await page.keyboard.press("Escape");
    await say("Each hidden gate is worth a hundred and eighty points for being crossed. With three, a perfect flight has 540.", {
      aside: true,
    });
    await say("They are timed as well. The pilots do not know where they are, so they cannot aim at their times.", {
      aside: true,
    });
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
    await narrate("{Choose 2.A2}.", async () => {
      await page.getByRole("combobox", { name: "Task type Choose a task type" }).click();
      await page.locator(".my-react-select__option").getByText("2.A2 Precision navigation", { exact: true }).click();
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
    // A page load follows the click: hide it
    await narrate("Then {press Create navigation task}.", async () => {
      await highlight(page.getByRole("button", { name: "Create navigation task" }), { durationMs: 1500 });
    });
    // Out of the zoom on the button first, or the crossfade after the hidden part shows the next page zoomed in
    await camera("wide");
    // ── Hidden: the task page loads, three fictional pilots fly the task, and the flight order of the first is made ──
    await startHidden();
    await page.getByRole("button", { name: "Create navigation task" }).click();
    const proceed = page.getByRole("button", { name: "Continue" });
    if (await proceed.isVisible({ timeout: 3000 }).catch(() => false)) await proceed.click();
    await page.waitForURL(/\/mission-dashboard\/\d+\/task\/\d+/);
    // The first pilot flies perfectly, the second flies 900 m to the side of the hidden gate on the last leg (it is 0.5 NM wide,
    // so that is a missed gate), the third is 20 s late at the hidden gate on the second leg and on time everywhere else. The live
    // map draws #1 red, #2 green, #3 blue: the pilot whose track is followed must not be the blue one.
    const flown = await backend("tutorial_flights", [
      "--owner", account.email, "--task", ROUTE, "--contest", CONTEST, "--flights", "3",
      "--recipe", "paths", "--paths", `${MISSED_GATE}:900;${LATE_GATE}:20s`, "--json",
    ]);
    const contestId: number = flown.contest.id;
    const taskId: number = flown.task.id;
    const ids: number[] = flown.contestants.map((c: any) => c.id);
    const names: string[] = flown.contestants.map((c: any) => c.name);
    const foPath = await flightOrder(taskId, ids[0]);
    // Read the times for the replay now: after showPdf the page is not a page of the site
    const missed = await gateTimes(contestId, taskId, MISSED_GATE);
    const finish = await gateTimes(contestId, taskId, "Finish");
    await page.goto(`/declaration/${ids[0]}`);
    await page.getByRole("heading", { name: "Times", exact: true }).waitFor();
    await page.waitForTimeout(800);
    await endHidden();
    await camera("auto");

    // ── The declaration ──
    await chapter("The declaration");
    const times = page.locator(".card", { has: page.getByRole("heading", { name: "Times", exact: true }) });
    await narrate(
      "Before take-off the pilot declares {when they will cross} each turn point and the finish, in minutes and seconds after the start point.",
      async () => {
        await highlight(times, { label: "The declared times", durationMs: 6000 });
      },
    );
    await say(
      "The hidden gates are not asked for. Their times are worked out between the declared times, as if each leg were flown at one steady speed.",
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
    await narrate("In the flight order, {the table} gives the declared times as the gate times the pilot must hit.", async () => {
      await highlight(await pdfRegion(3, { x: 0.04, y: 0.03, width: 0.64, height: 0.12 }), {
        label: "The declared times",
        durationMs: 5000,
      });
    });
    await startHidden();
    await showPdf(foPath, { pages: [4], width: "page" });
    await endHidden();
    await narrate("The {map} draws the route, with minute marks along each leg.", async () => {
      await zoomPdf(4, { y: 0.29, height: 0.4, x: 0.18, width: 0.68 });
    });
    await say("The hidden gates are not on it. Following the line at an even pace is how the pilot finds them.", { aside: true });

    // ── Three flights ──
    // The replay starts 40 s before the second pilot's planned time at the hidden gate on the last leg, at 8 times, following that
    // pilot: the green track passes 900 m to the side of the gate
    const start = new Date(missed[ids[1]] - 40 * 1000).toISOString();
    await startHidden();
    await page.goto(
      `/competition-map/${contestId}/${taskId}?mode=playback&autoplay=true&speed=8&time=${encodeURIComponent(start)}&contestant=${ids[1]}`,
    );
    await page.locator(".leaflet-container").waitFor();
    // One zoom step in (the map follows the selected pilot): the 900 m beside the gate reads clearly
    await page.locator(".leaflet-container").focus();
    await page.keyboard.press("Equal");
    await page.waitForTimeout(1500);
    await endHidden();
    await chapter("Three flights");
    await camera("wide");
    await say("On the live map, replay shows the flights. The hidden gates are drawn here, for you as the organiser.", {
      wait: false,
      aside: true,
    });
    await pause(7000);
    await say("The second pilot, in green, drifts off the last leg and passes well to the side of its hidden gate.", {
      wait: false,
      aside: true,
    });
    await pause(9000);
    await camera("auto");

    // ── The result ──
    const after = new Date(Math.max(...Object.values(finish)) + 2 * 60 * 1000).toISOString();
    await startHidden();
    // The last pilot to land (the third) first: selecting a pilot limits the replay clock to that pilot's flight, and selecting
    // another one afterwards keeps that limit, so a pilot who finished later would show an unfinished log
    await page.goto(`/competition-map/${contestId}/${taskId}?mode=playback&speed=8&time=${encodeURIComponent(after)}`);
    await page.locator(".leaflet-container").waitFor();
    await page.getByRole("list", { name: "Ranking" }).getByRole("button", { name: new RegExp(names[2]) }).click();
    await page.getByText(/520 of best 540/).waitFor();
    await page.getByRole("columnheader", { name: "Required" }).waitFor();
    await page.getByText(/Downloading data/).waitFor({ state: "hidden", timeout: 60000 });
    await page.waitForTimeout(1500);
    await endHidden();
    await chapter("The result");
    const gates = page.locator("table", { has: page.getByRole("columnheader", { name: "Required" }) });
    await narrate("The {third pilot} was on time at both turn points and at the finish.", async () => {
      await highlight(gates, { durationMs: 4000 });
    });
    await narrate(
      "But the speed on the second leg was not even: {twenty seconds late} at its hidden gate, so twenty points off.",
      async () => {
        await highlight(gates.locator("tr", { hasText: LATE_GATE }), { durationMs: 4500 });
      },
    );
    await narrate("That is {520 of 540 raw points}, and a score of 963.", async () => {
      await highlight(page.getByText(/of best 540/).locator("xpath=.."), { durationMs: 4000 });
    });
    await narrate("Now {the second pilot}, who left the line.", async () => {
      await page.getByRole("tab", { name: "Ranking", exact: true }).click();
      await page.getByRole("list", { name: "Ranking" }).getByRole("button", { name: new RegExp(names[1]) }).click();
    });
    await narrate(
      "{The missed hidden gate} loses its hundred and eighty, and a hundred and eighty more for its time.",
      async () => {
        await highlight(gates.locator("tr", { hasText: MISSED_GATE }), { durationMs: 5000 });
      },
    );
    await narrate("That leaves {180 of 540}, and a score of 333.", async () => {
      await highlight(page.getByText(/of best 540/).locator("xpath=.."), { durationMs: 4000 });
    });
    await narrate("The {ranking}: the first pilot flew perfectly and has the full thousand.", async () => {
      await page.getByRole("tab", { name: "Ranking", exact: true }).click();
      await highlight(page.getByRole("list", { name: "Ranking" }), { durationMs: 4000 });
    });
    await say(
      "That is task 2.A2: times the pilots declare for the turn points, and hidden gates that check both the line and an even speed.",
      { aside: true },
    );
  },
});

import { defineTutorial } from "../src/runner/tutorial";

const ROUTE = "Task 2.A1 Curve navigation";
const CONTEST = "Starmoen Training Day";

// The route near Starmoen: SP, WP 2, a curved leg to WP 3, FP. Turns of about 40 and 70 degrees, legs of 7 to 8 km. Everything is
// below the toolbar and the banner at zoom 12 around VIEW, and the whole route fits one screen.
const VIEW = [60.792, 11.22, 12] as const;
const SP = [60.775, 11.12] as const;
const WP2 = [60.83, 11.19] as const;
const WP3 = [60.8, 11.32] as const; // the end of the curved leg
const FP = [60.745, 11.25] as const;

// The editor's curve: the control point is 0.2 of the chord to the side, in degrees (createBackboneRoutePoint)
const curveAt = (a: readonly number[], b: readonly number[], t: number): [number, number] => {
  const controlLat = (a[0] + b[0]) / 2 + (b[1] - a[1]) * 0.2;
  const controlLng = (a[1] + b[1]) / 2 - (b[0] - a[0]) * 0.2;
  const u = 1 - t;
  return [u * u * a[0] + 2 * u * t * controlLat + t * t * b[0], u * u * a[1] + 2 * u * t * controlLng + t * t * b[1]];
};
const between = (a: readonly number[], b: readonly number[], t: number): [number, number] => [
  a[0] + (b[0] - a[0]) * t,
  a[1] + (b[1] - a[1]) * t,
];

// The hidden gates: one on the first leg, two on the curve, one on the last leg. The editor names them Secret 4 to Secret 7.
// Four gates share the 1000 points of the hidden gates: 250 each.
const H1 = between(SP, WP2, 0.4);
const H2 = curveAt(WP2, WP3, 0.3);
const H3 = curveAt(WP2, WP3, 0.7);
const H4 = between(WP3, FP, 0.6);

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
  title: "Task 2.A1 Curve navigation with time estimation",
  subtitle: "Draw a route with a curve and hidden gates, make the task, and follow the declaration, the flight order and three flights.",
  series: "Route creation",
  next: "",
  description: [
    "Curve navigation with time estimation (CIMA task 2.A1) asks the pilot to fly a drawn course, curves included, as precisely as " +
      "possible, and to say beforehand when they will be over each turn point. Hidden gates along the course check that it was " +
      "flown, in order and in the right direction. They share 1000 points, and each turn point is worth up to 180 more, less one " +
      "point for every second away from the declared time.",
    "This tutorial is for contest organisers, and useful for pilots who want to see what is expected of them. It draws the route " +
      "in the route editor of Air Sports Live Tracking, with a curved leg and four hidden gates, makes the task, and shows the " +
      "longest allowed time, the pilot's declaration and the flight order. Three generated pilots then fly it: one perfectly, one " +
      "late at a turn point and one who cuts the curve, and the video shows what each of them scores and why.",
  ],
  learn: [
    "Draw a route with a curved leg, guided by the route editor",
    "Place hidden gates on the curve and on the straight legs",
    "Create the 2.A1 task, and find where to set the longest time from SP to FP",
    "See what the pilot declares: the times at the turn points and the finish",
    "Read the flight order made from the declaration",
    "Follow the flights on the live map and understand each pilot's score",
  ],
  links: [
    { label: "Route editor", url: "/routeeditor/" },
    { label: "CIMA task guide, 2.A1 curve navigation", url: "airsports.no/docs/11_CIMA_Task_Guide" },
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
      "This tutorial builds a route for task 2.A1, curve navigation with time estimation. Then it makes the task, and follows it to three scored flights.",
      { aside: true },
    );

    // ── Choose the task ──
    await chapter("Choose the task");
    await say("A new route starts with a question: what is this route for?", { aside: true });
    await narrate("Choose {2.A1, curve navigation}.", async () => {
      await page.getByRole("button", { name: /2\.A1 Curve navigation/ }).click();
    });
    await map.view(...VIEW);
    await narrate("The guide lists what the route needs: {the route waypoints}, from the start point to the finish point.", async () => {
      await highlight(page.locator('[data-step="route_waypoint"]'), { label: "Step 1: the waypoints", durationMs: 3000 });
    });
    await narrate("{At least one curved leg}. And, if you want them, hidden gates.", async () => {
      await highlight(page.locator('[data-step="curved_leg"]'), { label: "Step 2: a curve", durationMs: 3000 });
    });

    // ── The route and its curve ──
    await chapter("The route and its curve");
    await narrate("Click {the start point}, and {the first turn point}.", async () => {
      await map.click(...SP);
      await map.click(...WP2);
    });
    await narrate("For a curved leg, {tick Add Curved Leg} before you click {the curve's end}.", async () => {
      await page.getByRole("checkbox", { name: "Add Curved Leg" }).check();
      await map.click(...WP3);
    });
    await narrate("Untick it again, and {click the finish point}.", async () => {
      await page.getByRole("checkbox", { name: "Add Curved Leg" }).uncheck();
      await map.click(...FP);
    });
    await say("You can also select a waypoint later and choose Make Curved. The turn points are the time gates of the task.", {
      aside: true,
    });
    await narrate("{Done, next step} ends the step.", async () => {
      await page.locator('[data-step="route_waypoint"]').getByRole("button", { name: "Done, next step" }).click();
    });

    // ── Hidden gates ──
    await chapter("Hidden gates");
    await say("Hidden gates are what make the pilot follow the curve. The pilots do not know where they are.", { aside: true });
    await narrate("Choose {Hidden gate} in the toolbar.", async () => {
      await page.getByRole("button", { name: "Hidden gate", exact: true }).click();
    });
    await narrate("Click {the first leg}.", async () => {
      await map.click(...H1);
    });
    await narrate("Put {two on the curve}, where a pilot who cuts it will miss them.", async () => {
      await map.click(...H2);
      await map.click(...H3);
    });
    await narrate("And {one on the last leg}.", async () => {
      await map.click(...H4);
    });
    await page.keyboard.press("Escape");
    await say("Together the hidden gates are worth a thousand points. With four, each is worth two hundred and fifty.", {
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
    await narrate("{Choose 2.A1}.", async () => {
      await page.getByRole("combobox", { name: "Task type Choose a task type" }).click();
      await page.locator(".my-react-select__option").getByText("2.A1 Curve navigation with time estimation", { exact: true }).click();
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
    await page.getByRole("button", { name: "Create navigation task" }).click();
    // The dialog opens a moment after the click: the sentence starts as the warning is shown, and the click is made as "continue" is said
    await narrate(
      "{The editor warns} about the corridor at the curve. This task has no corridor, so {continue}.",
      async () => {
        await highlight(page.locator(".alert-warning"), { durationMs: 2500 });
        await page.getByRole("button", { name: "Continue" }).click();
      },
    );
    // ── Hidden: the task page loads, three fictional pilots fly the task, and the flight order of the first is made ──
    await startHidden();
    await page.waitForURL(/\/mission-dashboard\/\d+\/task\/\d+/);
    // The first pilot flies perfectly, the second is 14 s late at WP 2, the third flies straight from WP 2 to WP 3 and so misses the
    // two hidden gates on the curve. Scores: 1000, 990 (1346 of 1360) and 632 (860 of 1360).
    const flown = await backend("tutorial_flights", [
      "--owner", account.email, "--task", ROUTE, "--contest", CONTEST, "--flights", "3",
      "--recipe", "paths", "--paths", "WP 2:14s;WP 3:cut", "--json",
    ]);
    const contestId: number = flown.contest.id;
    const taskId: number = flown.task.id;
    const ids: number[] = flown.contestants.map((c: any) => c.id);
    const names: string[] = flown.contestants.map((c: any) => c.name);
    const foPath = await flightOrder(taskId, ids[0]);
    // Read the times for the replay now: after showPdf the page is not a page of the site
    const wp2 = await gateTimes(contestId, taskId, "WP 2");
    const finish = await gateTimes(contestId, taskId, "Finish");
    await page.goto(`/mission-dashboard/${contestId}/task/${taskId}`);
    await page.getByText("Contestants (3)").waitFor();
    await page.waitForTimeout(800);
    await endHidden();

    // ── Tmax ──
    await chapter("The longest time");
    await narrate("The task now has {three contestants}, generated pilots who have flown it already.", async () => {
      await highlight(page.getByRole("table"), { durationMs: 3500 });
    });
    await narrate("In the {Manage} menu, choose Update.", async () => {
      await page.getByText("Manage", { exact: true }).click();
      await page.getByRole("button", { name: "Update", exact: true }).click();
    });
    const tmax = page.locator("fieldset", { hasText: "Longest time from SP to FP (Tmax)" });
    await narrate(
      "For 2.A1 it has {the longest time from SP to FP}. A pilot who declares a later finish is asked for an earlier one. Empty means no limit.",
      async () => {
        await highlight(tmax, { durationMs: 6000 });
      },
    );
    await page.locator("dialog[open]").getByRole("button", { name: "✕" }).click();
    await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
    await page.mouse.move(1750, 950);

    // ── The declaration ──
    await startHidden();
    await page.goto(`/declaration/${ids[0]}`);
    await page.getByRole("heading", { name: "Times", exact: true }).waitFor();
    await page.waitForTimeout(800);
    await endHidden();
    await chapter("The declaration");
    const times = page.locator(".card", { has: page.getByRole("heading", { name: "Times", exact: true }) });
    await narrate(
      "Before take-off the pilot declares {when they will cross} each turn point and the finish, in minutes and seconds after the start point.",
      async () => {
        await highlight(times, { label: "The declared times", durationMs: 6000 });
      },
    );
    await say("Points on the curve are not asked for. A turn point without a time is scored against the time from the planned speed.", {
      aside: true,
    });
    await narrate("The pilot {saves} on this page, made for a phone, until take-off. You can also enter it for the pilot.", async () => {
      await highlight(page.getByRole("button", { name: /Save declaration/ }), { durationMs: 3500 });
    });

    // ── Flight order ──
    // The 20 MB flight order takes a while to draw: each page is loaded hidden
    await startHidden();
    await showPdf(foPath, { pages: [3], width: 0.62 });
    await endHidden();
    await chapter("Flight order");
    await narrate(
      "In the flight order, {the table} gives the declared times as the gate times the pilot must hit.",
      async () => {
        await highlight(await pdfRegion(3, { x: 0.04, y: 0.03, width: 0.64, height: 0.12 }), {
          label: "The declared times",
          durationMs: 5000,
        });
      },
    );
    await startHidden();
    await showPdf(foPath, { pages: [4], width: "page" });
    await endHidden();
    await narrate("The {map} draws the course with its curve, and minute marks along it.", async () => {
      await zoomPdf(4, { y: 0.32, height: 0.34, x: 0.22, width: 0.62 });
    });
    await say("The hidden gates are not on it. The pilot only knows that the line must be followed.", { aside: true });

    // ── Three flights ──
    // The replay starts 25 s before the second pilot's planned time at WP 2, at 12 times: the second pilot (green) is on the curve from
    // about 3 s to 19 s, the third (blue) reaches WP 2 at about 24 s and WP 3, along the chord, at about 44 s
    const start = new Date(wp2[ids[1]] - 25 * 1000).toISOString();
    await startHidden();
    await page.goto(`/competition-map/${contestId}/${taskId}?mode=playback&autoplay=true&speed=12&time=${encodeURIComponent(start)}`);
    await page.locator(".leaflet-container").waitFor();
    await page.getByRole("list", { name: "Ranking" }).waitFor();
    await endHidden();
    await chapter("Three flights");
    await camera("wide");
    await say("On the live map, replay shows the flights. The hidden gates are drawn here, for you as the organiser.", {
      wait: false,
      aside: true,
    });
    await pause(8000);
    await say("The second pilot, in green, follows the curve through its two hidden gates.", { wait: false, aside: true });
    await pause(13000);
    await say("Now the third pilot, in blue. At WP 2 this pilot flies straight to WP 3 instead, and misses both.", {
      wait: false,
      aside: true,
    });
    await pause(22000);
    await camera("auto");

    // ── The result ──
    const after = new Date(Math.max(...Object.values(finish)) + 2 * 60 * 1000).toISOString();
    await startHidden();
    await page.goto(`/competition-map/${contestId}/${taskId}?mode=playback&speed=8&time=${encodeURIComponent(after)}&contestant=${ids[2]}`);
    await page.locator(".leaflet-container").waitFor();
    await page.getByText(/860 of best 1360/).waitFor();
    await page.waitForTimeout(1500);
    await endHidden();
    await chapter("The result");
    const gates = page.locator("table", { has: page.getByRole("columnheader", { name: "Required" }) });
    await narrate(
      "The third pilot's log: {both hidden gates on the curve} are missed, two hundred and fifty raw points each. The turn points were on time.",
      async () => {
        await highlight(gates, { durationMs: 5500 });
      },
    );
    await narrate(
      "{A perfect flight} here is worth 1360 raw points: a thousand for the gates and 180 for each turn point. This pilot has 860, and scores 632.",
      async () => {
        await highlight(page.getByText(/860 of best 1360/).locator("xpath=.."), { durationMs: 6000 });
      },
    );
    await narrate("The {second pilot} was fourteen seconds late at WP 2.", async () => {
      await page.getByRole("tab", { name: "Ranking", exact: true }).click();
      await page.getByRole("list", { name: "Ranking" }).getByRole("button", { name: new RegExp(names[1]) }).click();
    });
    await narrate("That is {fourteen points} off, and a score of 990.", async () => {
      await highlight(gates.locator("tr", { hasText: "WP 2" }), { durationMs: 3500 });
    });
    await narrate("The {ranking}: the first pilot flew perfectly and has the full thousand.", async () => {
      await page.getByRole("tab", { name: "Ranking", exact: true }).click();
      await highlight(page.getByRole("list", { name: "Ranking" }), { durationMs: 4000 });
    });
    await say("That is task 2.A1: a curved course, hidden gates to keep the pilots on it, and times the pilots set themselves.", {
      aside: true,
    });
  },
});

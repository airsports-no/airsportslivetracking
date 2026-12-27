import { defineTutorial } from "../src/runner/tutorial";

const ROUTE = "Task 2.A8 Precision navigation ANR";
const CONTEST = "Starmoen Training Day";
// The corridor of the task: one width for the whole route, in nautical miles
const CORRIDOR_WIDTH = "0.4";

// The loop of the ANR route video: four legs near Starmoen, 2.8 to 4.3 NM long, turns of about 80, 95 and 55 degrees. The whole
// route fits one screen at zoom 12 around VIEW, below the toolbar, and saves as "Route Valid"
const VIEW = [60.787, 11.225, 12] as const;
const SP = [60.77, 11.13] as const;
const WP2 = [60.825, 11.175] as const;
const WP3 = [60.812, 11.32] as const;
const WP4 = [60.762, 11.29] as const;
const FP = [60.745, 11.2] as const;
// The pilots after the first: #2 flies 700 m wide of WP 3 (about two minutes outside the corridor), #3 crosses the finish 25 s late
const PATHS = "WP 3:-700;Finish:25s";

export default defineTutorial({
  title: "Task 2.A8 Precision navigation Air Nav Race",
  subtitle: "Draw the route, make the task with its corridor, and see how three flights are scored from 2000 points.",
  series: "Route creation",
  next: "",
  description: [
    "In the Air Navigation Race of the microlight catalogue (CIMA task 2.A8) the pilot flies inside a corridor along the route and " +
      "crosses the start and the finish at calculated times. Every pilot starts with 2000 points and loses points for seconds " +
      "outside the corridor, for time errors at the start and the finish, and for backtracking. The task score is half the points " +
      "that are left, so it never depends on the other pilots.",
    "This tutorial is for contest organisers, and useful for pilots who want to see what is expected of them. It draws the route " +
      "in the route editor of Air Sports Live Tracking, makes the 2.A8 task with its corridor width and the CIMA ANR scorecard, " +
      "and shows the rules and the flight order. Three generated pilots then fly it: one perfectly, one who leaves the corridor " +
      "for almost two minutes and one who is late at the finish, and the video shows what each of them scores and why.",
  ],
  learn: [
    "Draw a 2.A8 route with the route editor's guide",
    "Create the 2.A8 task and set its corridor width",
    "Read the rules of the CIMA ANR scorecard: 2000 points less the penalties",
    "Find the corridor and the start and finish times on the flight order",
    "Follow a pilot who leaves the corridor on the live map",
    "Understand each pilot's score on the fixed scale",
  ],
  links: [
    { label: "Route editor", url: "/routeeditor/" },
    { label: "CIMA task guide, 2.A8 ANR", url: "airsports.no/docs/11_CIMA_Task_Guide" },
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
      "This tutorial builds a route for task 2.A8, the Air Navigation Race. Then it makes the task, and follows it to three scored flights.",
      { aside: true },
    );

    // ── Choose the task ──
    await chapter("Choose the task");
    await say("A new route starts with a question: what is this route for?", { aside: true });
    await narrate("Choose {2.A8, precision navigation ANR}.", async () => {
      await page.getByRole("button", { name: /^2\.A8 Precision navigation ANR/ }).click();
    });
    await map.view(...VIEW);
    await narrate("The guide asks only for {the route waypoints}: the start point, the turning points and the finish point.", async () => {
      await highlight(page.locator('[data-step="route_waypoint"]'), { label: "The waypoints", durationMs: 4000 });
    });

    // ── The route ──
    await chapter("The route");
    await narrate("Click {the start point}.", async () => {
      await map.click(...SP);
    });
    await narrate("Then {each turning point}, in the order they are flown.", async () => {
      await map.click(...WP2);
      await map.click(...WP3);
      await map.click(...WP4);
    });
    await narrate("And {the finish point}.", async () => {
      await map.click(...FP);
    });
    await narrate("{Done, next step} ends the step.", async () => {
      await page.locator('[data-step="route_waypoint"]').getByRole("button", { name: "Done, next step" }).click();
    });
    await say(
      "The gate widths and timing checks of the points do not matter here: the task gives the corridor one width. The video An ANR corridor route shows the route in more detail.",
      { aside: true },
    );
    await narrate("Give the route {a name}.", async () => {
      await page.getByRole("textbox", { name: "Route Name" }).fill(ROUTE);
    });
    // Saving reloads the editor, which shows another part of the map for a moment: the click is hidden
    await narrate("Then {save it}.", async () => {
      await highlight(page.getByRole("button", { name: "Save Route" }), { durationMs: 1500 });
    });
    await camera("wide");

    // ── Create the task ──
    await startHidden();
    await page.getByRole("button", { name: "Save Route" }).click();
    await page.waitForURL(/\/routeeditor\/edit\/\d+/);
    await page.waitForTimeout(1500);
    await page.goto("/routeeditor/");
    await page.getByRole("searchbox", { name: "Search routes by name" }).fill(ROUTE);
    await page.getByRole("button", { name: "Create task" }).waitFor();
    await page.mouse.move(1750, 950);
    await page.waitForTimeout(800);
    await endHidden();
    await camera("auto");
    await chapter("Create the task");
    await narrate("In the route list, press {Create task}.", async () => {
      await page.getByRole("button", { name: "Create task" }).click();
    });
    await narrate("{Choose 2.A8}.", async () => {
      await page.getByRole("combobox", { name: "Task type Choose a task type" }).click();
      await page.locator(".my-react-select__option").getByText(/^2\.A8/).click();
    });
    await narrate("{Choose the contest}.", async () => {
      await page.getByRole("combobox", { name: /Contest/ }).click();
      await page.getByRole("option", { name: CONTEST }).click();
    });
    await narrate("The {corridor width} is one number for the whole route, in nautical miles.", async () => {
      await page.getByLabel("Corridor width (NM)").fill(CORRIDOR_WIDTH);
    });
    await say("0.4 keeps the pilot within 0.2 of the line on either side. Rounded corners are explained in the ANR route video.", {
      aside: true,
    });
    await narrate("Then press {Next}.", async () => {
      await page.getByRole("button", { name: "Next" }).click();
    });
    await narrate("Give the task {a name and its times}.", async () => {
      await page.getByRole("textbox", { name: "Name" }).fill(ROUTE);
      // Early today: the generated flights must be in the past
      await page.getByRole("textbox", { name: "Start time" }).fill(`${day(0)}T06:00`);
      await page.getByRole("textbox", { name: "Finish time" }).fill(`${day(0)}T18:00`);
    });
    await narrate(
      "The task gets the {CIMA ANR scorecard}. The score is on a fixed scale: it never depends on the other pilots.",
      async () => {
        await highlight(page.getByText("How this task is scored", { exact: true }).locator("xpath=../.."), { durationMs: 4500 });
      },
    );
    await narrate("Then {press Create navigation task}.", async () => {
      await highlight(page.getByRole("button", { name: "Create navigation task" }), { durationMs: 1500 });
    });
    await camera("wide");
    await startHidden();
    await page.getByRole("button", { name: "Create navigation task" }).click();
    const proceed = page.getByRole("button", { name: "Continue" });
    if (await proceed.isVisible({ timeout: 3000 }).catch(() => false)) await proceed.click();
    await page.waitForURL(/\/mission-dashboard\/\d+\/task\/\d+/);
    await page.getByRole("link", { name: "Scorecard" }).waitFor();
    await page.waitForTimeout(1000);
    await endHidden();
    await camera("auto");
    await say("Nothing is declared in 2.A8. The times at the start and the finish follow from the pilot's airspeed and the wind.", {
      aside: true,
    });

    // ── The rules ──
    await chapter("The rules");
    // The scorecard page is white while it loads: the click is hidden
    await narrate("The rules are explained {in the scorecard}.", async () => {
      await highlight(page.getByRole("link", { name: "Scorecard" }), { durationMs: 1500 });
    });
    await camera("wide");
    await startHidden();
    await page.getByRole("link", { name: "Scorecard" }).click();
    await page.getByRole("button", { name: /^Corridor/ }).waitFor();
    await page.waitForTimeout(1000);
    await endHidden();
    await camera("auto");
    const made = page.getByText(/raw points are made of/).locator("xpath=following-sibling::ul[1]");
    await narrate("{Every pilot starts with two thousand points}, and loses points for mistakes.", async () => {
      await highlight(made.locator("li").nth(0), { durationMs: 3000 });
    });
    await narrate("{Outside the corridor}, three points a second after five seconds of grace.", async () => {
      await highlight(made.locator("li").nth(1), { durationMs: 3500 });
    });
    await narrate(
      "{At the start and the finish}, three points a second after one second, at most two hundred.",
      async () => {
        await highlight(made.locator("li").nth(2), { durationMs: 4000 });
      },
    );
    await say("Both gates are 0.6 nautical miles wide, whatever the corridor. A crossing beside the gate counts as missed.", {
      aside: true,
    });
    await narrate("And {every backtrack or circle} costs two hundred.", async () => {
      await highlight(made.locator("li").nth(5), { durationMs: 3000 });
    });
    await narrate("{The task score} is a thousand times the points left, divided by two thousand.", async () => {
      await highlight(page.getByText(/^From raw points to the task score/).locator("xpath=following-sibling::p[1]"), {
        durationMs: 4000,
      });
    });
    const corridorCard = page.locator(".card").filter({ has: page.locator("h3", { hasText: /^Corridor/ }) });
    await narrate("You can change the corridor's values under {Corridor}.", async () => {
      await corridorCard.scrollIntoViewIfNeeded();
      await page.getByRole("button", { name: /^Corridor/ }).click();
    });

    // ── Hidden: three fictional pilots fly the task, and the flight order of the first is made ──
    await startHidden();
    // The first pilot flies perfectly, the second 700 m wide of WP 3 (about two minutes outside the corridor), the third crosses
    // the finish 25 s late. The live map draws #1 red, #2 green, #3 blue: the pilot whose track is followed is the green one.
    const flown = await backend("tutorial_flights", [
      "--owner", account.email, "--task", ROUTE, "--contest", CONTEST, "--flights", "3",
      "--recipe", "paths", "--paths", PATHS, "--json",
    ]);
    const contestId: number = flown.contest.id;
    const taskId: number = flown.task.id;
    const ids: number[] = flown.contestants.map((c: any) => c.id);
    const names: string[] = flown.contestants.map((c: any) => c.name);
    // The time the pilot left the corridor, less a lead, from the pilot's log: the entry is written when the pilot is back inside
    const beforeExcursion = async (id: number, leadSeconds: number): Promise<string> =>
      page.evaluate(async ([contest, task, contestant, lead]) => {
        const response = await fetch(`/api/v1/contests/${contest}/navigationtasks/${task}/contestants/${contestant}/score_data/`);
        const data: any = await response.json();
        const entries: any[] = data.log_entries ?? data.score_log_entries ?? [];
        const entry = entries.find((e) => /outside corridor/i.test(e.message ?? e.string ?? ""));
        if (!entry) throw new Error("no corridor entry: " + JSON.stringify(entries).slice(0, 400));
        const seconds = Number(/\((\d+) s\)/.exec(entry.message ?? entry.string)?.[1] ?? 0);
        return new Date(new Date(entry.time).getTime() - (seconds + lead) * 1000).toISOString();
      }, [contestId, taskId, id, leadSeconds] as const);
    // Read on a page of the site: the PDF viewer shown next is not one, and a fetch from it gets no answer of the site
    const outside = await beforeExcursion(ids[1], 8);
    const after = new Date(Date.parse(flown.busy_window.end) + 15 * 60 * 1000).toISOString();
    const fo = await flightOrder(taskId, ids[0]);
    await showPdf(fo, { pages: [4], width: "page" });
    await endHidden();

    // ── The flight order ──
    await chapter("The flight order");
    await narrate("On the pilot's map, {the corridor} is drawn along the route, with the start and finish lines in red.", async () => {
      await zoomPdf(4, { y: 0.33, height: 0.32, x: 0.1, width: 0.8 });
    });
    await say("The start and finish lines carry their times. The marks along the corridor count the minutes in between.", {
      aside: true,
    });

    // ── A flight outside the corridor ──
    const log = () => page.getByRole("list", { name: "Navigation log" });
    const gates = page.locator("table", { has: page.getByRole("columnheader", { name: "Required" }) });
    await startHidden();
    await page.goto(
      `/competition-map/${contestId}/${taskId}?mode=playback&speed=12&contestant=${ids[1]}&time=${encodeURIComponent(outside)}`,
    );
    await page.locator(".leaflet-container").waitFor();
    await log().waitFor();
    await page.getByText(/Downloading data/).waitFor({ state: "hidden", timeout: 60000 });
    // The map flies to a gate when its row of the gates table is clicked (and the replay clock goes to its passage); the clock is
    // then set back with the replay slider, so that the map shows the gate's surroundings when Play is pressed
    await gates.getByRole("button").filter({ hasText: "WP 3" }).click();
    await page.waitForTimeout(2500);
    await page.getByRole("slider", { name: "Replay time" }).evaluate((element, value) => {
      const input = element as HTMLInputElement;
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, String(value));
      input.dispatchEvent(new Event("input", { bubbles: true }));
      input.dispatchEvent(new Event("change", { bubbles: true }));
    }, new Date(outside).getTime());
    await page.waitForTimeout(1000);
    // One zoom step in, round the gate: the keyboard zooms by whole steps
    await page.locator(".leaflet-container").focus();
    await page.keyboard.press("Equal");
    await page.waitForTimeout(600);
    await page.mouse.move(1750, 950);
    await page.waitForTimeout(1500);
    await endHidden();
    await chapter("Outside the corridor");
    await camera("wide");
    await say("Three generated pilots have flown the task. The second one, in green, flew wide on the way to the third turning point.", {
      aside: true,
    });
    await narrate("{Press Play}.", async () => {
      await page.getByRole("button", { name: "Play", exact: true }).click();
    });
    await say("Watch the track leave the corridor, and take a long stretch to find it again.", { wait: false, aside: true });
    await pause(10000);
    await camera("auto");
    await narrate("{A hundred and ten seconds} outside. Five are free, and a hundred and five at three points make 315.", async () => {
      await highlight(log().getByRole("button").filter({ hasText: /Outside corridor/ }), { durationMs: 5000 });
    });

    // ── The result ──
    await startHidden();
    await page.goto(`/competition-map/${contestId}/${taskId}?mode=playback&time=${encodeURIComponent(after)}`);
    await page.locator(".leaflet-container").waitFor();
    await page.getByText(/Downloading data/).waitFor({ state: "hidden", timeout: 60000 });
    await page.getByRole("list", { name: "Ranking" }).getByRole("button", { name: new RegExp(names[1]) }).waitFor();
    await page.waitForTimeout(1500);
    await endHidden();
    await chapter("The result");
    await narrate("In {the ranking}, the first pilot flew perfectly and has the full thousand.", async () => {
      await highlight(page.getByRole("list", { name: "Ranking" }), { durationMs: 4000 });
    });
    // The last pilot to land (the third) first: selecting a pilot limits the replay clock to that pilot's flight, and selecting
    // another one afterwards keeps that limit, so a pilot who finished later would show an unfinished log
    await narrate("The {third pilot} stayed in the corridor, and crossed the start on time.", async () => {
      await page.getByRole("list", { name: "Ranking" }).getByRole("button", { name: new RegExp(names[2]) }).click();
      await highlight(gates, { durationMs: 4000 });
    });
    await narrate("But {the finish was twenty-five seconds late}: twenty-four beyond the grace, at three points, make 72.", async () => {
      await highlight(gates.locator("tr", { hasText: "Finish" }), { durationMs: 5000 });
    });
    await narrate("That leaves {1928 of 2000 points}, and a score of 964.", async () => {
      await highlight(page.getByText(/of scale 2000/).locator("xpath=.."), { durationMs: 4000 });
    });
    await narrate("The {second pilot} kept 1685 points. Half of that, rounded up, is 843.", async () => {
      await page.getByRole("tab", { name: "Ranking", exact: true }).click();
      await page.getByRole("list", { name: "Ranking" }).getByRole("button", { name: new RegExp(names[1]) }).click();
      await highlight(page.getByText(/of scale 2000/).locator("xpath=.."), { durationMs: 4000 });
    });
    await say("Had the first pilot lost points as well, nobody would have a thousand: the scale is the same for everybody.", {
      aside: true,
    });
    await say(
      "That is task 2.A8: two thousand points to keep, a corridor to stay in, and two times to meet, at the start and the finish.",
      { aside: true },
    );
  },
});

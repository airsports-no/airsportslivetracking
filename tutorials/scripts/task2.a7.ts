import { defineTutorial } from "../src/runner/tutorial";

const ROUTE = "Task 2.A7 Circle";
const CONTEST = "Starmoen Training Day";

// No route path: four markers near Starmoen. The run in goes from SP due east over CM; X lies on that line 400 m past CM (between
// the rings of the smallest and the largest radius, crossed on the straight run before the turn begins), so the line through CM and
// X is the line SP-CM, and the scored circle begins and ends where the pilot crosses it again after the half turn, on the side of
// SP. WP is 1200 m north of CM, outside the largest radius (750 m), so that no circle crosses its gate.
// At zoom 14 near 60.8 N a metre is about 0.21 px: SP is 320 px west of CM, the red ring 160 px round it.
const VIEW = [60.8035, 11.212, 14] as const;
const CM = [60.8, 11.22] as const;
const SP = [60.8, 11.19238] as const; // 1500 m west of CM
const X = [60.8, 11.22737] as const; // 400 m east of CM
const WP = [60.81078, 11.22] as const; // 1200 m north of CM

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
  title: "Task 2.A7 Circle",
  subtitle: "Place the four circle markers, make the task, and see how three circles are scored.",
  series: "Route creation",
  next: "",
  description: [
    "In the circle (CIMA task 2.A7) the pilot flies a straight line over the start point and the centre marker, banks left and " +
      "flies a circle round the centre, with a radius of their own choosing between 200 and 750 metres. The first half turn is " +
      "for orientation. The next full circle, from the entry line X back to it, is scored: the rounder it is, the closer the " +
      "score comes to the maximum of 250. The score is on a fixed scale and never depends on the other pilots.",
    "This tutorial is for contest organisers, and useful for pilots who want to see what is expected of them. It places the four " +
      "markers in the route editor of Air Sports Live Tracking, makes the task and shows the circle's rules in its scorecard. " +
      "Three generated pilots then fly it: one a perfect circle, one whose radius varies, and one who circles beside the centre " +
      "marker. The video shows what each of them scores and why.",
  ],
  learn: [
    "Place the circle start, centre, entry and exit markers with the route editor's guide",
    "Know where to put the entry line X and the exit WP",
    "Create the 2.A7 task and find the circle's rules in its scorecard",
    "Follow a circle on the live map: the run in, the half turn and the scored circle",
    "Understand each pilot's score from Rmin and Rmax",
  ],
  links: [
    { label: "Route editor", url: "/routeeditor/" },
    { label: "CIMA task guide, 2.A7 circle", url: "airsports.no/docs/11_CIMA_Task_Guide" },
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
      "This tutorial builds a route for task 2.A7, the circle. Then it makes the task, and follows it to three scored flights.",
      { aside: true },
    );

    // ── Choose the task ──
    await chapter("Choose the task");
    await say("A new route starts with a question: what is this route for?", { aside: true });
    await narrate("Choose {2.A7, circle}.", async () => {
      await page.getByRole("button", { name: /^2\.A7 Circle/ }).click();
    });
    await map.view(...VIEW);
    await say("A circle has no route to follow, only four markers. The guide asks for each of them in turn.", { aside: true });
    await narrate("{The start point}, {the centre marker}, {the entry line}, and {the exit}.", async () => {
      await highlight(page.locator('[data-step="circle_start"]'), { durationMs: 1800 });
      await highlight(page.locator('[data-step="circle_center"]'), { durationMs: 1800 });
      await highlight(page.locator('[data-step="circle_entry"]'), { durationMs: 1800 });
      await highlight(page.locator('[data-step="circle_exit"]'), { durationMs: 1800 });
    });

    // ── The markers ──
    await chapter("The markers");
    await narrate("The tool for the first step is on. {Click the start point}, SP.", async () => {
      await map.click(...SP);
    });
    await narrate("Then {the centre marker}, CM. The pilot must fly over SP and CM in a straight line.", async () => {
      await map.click(...CM);
    });
    await say("The rings round CM show the smallest and the largest radius allowed: two hundred and seven hundred and fifty metres.", {
      aside: true,
    });
    await narrate("Put {the entry marker X} on the same line, just past the centre.", async () => {
      await map.click(...X);
    });
    await say(
      "The line through CM and X is the entry line. The pilot crosses it again after the first half turn, on the side of SP, and the scored circle begins there.",
      { aside: true },
    );
    await say("Do not put X before CM: the pilot must be past the centre when crossing it, or the entry does not count.", {
      aside: true,
    });
    await narrate("Last, {the exit WP}, where the pilot heads after the circle.", async () => {
      await map.click(...WP);
    });
    await say("Keep it outside the red ring. A circle that crosses the exit's gate ends there, before it is complete.", {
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
    // The site's route thumbnail of a route without a route path draws the whole world and holds up the Celery worker (finding
    // 2026-12-27): stop it, so that nothing else the site makes waits behind it
    await backend("tutorial_skip_thumbnail", ["--owner", account.email, "--route", ROUTE]);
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
    await narrate("{Choose 2.A7}.", async () => {
      await page.getByRole("combobox", { name: "Task type Choose a task type" }).click();
      await page.locator(".my-react-select__option").getByText("2.A7 Circle", { exact: true }).click();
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
      "The task gets the {CIMA scorecard}. The circle is scored on a fixed scale: it never depends on the other pilots.",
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
    await say("Nothing is declared in 2.A7. The pilot chooses the radius in the air.", { aside: true });

    // ── The rules ──
    await chapter("The rules");
    await narrate("The rules are explained {in the scorecard}.", async () => {
      await page.getByRole("link", { name: "Scorecard" }).click();
    });
    await page.getByRole("button", { name: /^Circle/ }).waitFor();
    const made = page.getByText(/raw points are made of/);
    await narrate(
      "{A perfect circle scores two hundred and fifty.} Rmin divided by Rmax, less a half, times five hundred.",
      async () => {
        await highlight(made.locator("xpath=following-sibling::ul[1]"), { durationMs: 5000 });
      },
    );
    await say("Flown to the right, or outside the radius limits, it scores nothing.", { aside: true });
    const percent = page.getByText("Percentage penalties", { exact: true });
    await narrate(
      "{CM outside the circle} costs the whole score, and more than two hundred feet between the highest and the lowest point, a fifth of it.",
      async () => {
        await highlight(percent.locator("xpath=following-sibling::ul[1]"), { durationMs: 5500 });
      },
    );
    const circleCard = page.locator(".card").filter({ has: page.locator("h3", { hasText: /^Circle/ }) });
    await narrate("You can change these limits under {Circle}.", async () => {
      await circleCard.scrollIntoViewIfNeeded();
      await page.getByRole("button", { name: /^Circle/ }).click();
      await circleCard.locator('.collapse > input[type="checkbox"]').check();
    });

    // ── Hidden: three fictional pilots fly the task ──
    await startHidden();
    // The first flies a perfect circle of 500 m, the second a radius between 450 and 550 m, the third circles a point 1200 m past
    // CM, so that CM is outside the circle. The live map draws #1 red, #2 green, #3 blue.
    const flown = await backend("tutorial_flights", [
      "--owner", account.email, "--task", ROUTE, "--contest", CONTEST, "--flights", "3",
      "--recipe", "paths", "--paths", "radius:450-550;beside:1200", "--json",
    ]);
    const contestId: number = flown.contest.id;
    const taskId: number = flown.task.id;
    const ids: number[] = flown.contestants.map((c: any) => c.id);
    const sp = await gateTimes(contestId, taskId, "SP");
    // From 25 s before the first pilot's SP, nobody selected: with a pilot selected the live map draws the markers' gate lines
    // instead of the rings. Speed 4: the circle of the first pilot (105 kt) takes about 25 s.
    const from = new Date(sp[ids[0]] - 25000).toISOString();
    await page.goto(`/competition-map/${contestId}/${taskId}?mode=playback&speed=4&time=${encodeURIComponent(from)}`);
    await page.locator(".leaflet-container").waitFor();
    await page.getByText(/Downloading data/).waitFor({ state: "hidden", timeout: 60000 });
    await page.getByRole("button", { name: "Hide the ranking panel" }).click();
    await page.waitForTimeout(1500);
    await endHidden();

    // ── The circle ──
    await chapter("The circle");
    await camera("wide");
    await narrate(
      "On the live map, {replay} shows the flights. The first pilot, in red, flies over SP and CM in a straight line.",
      async () => {
        await page.getByRole("button", { name: "Play", exact: true }).click();
      },
      { wait: false },
    );
    await pause(10000);
    await say("Past the centre, the pilot banks left. The first half turn is for orientation and is not scored.", {
      wait: false,
      aside: true,
    });
    await pause(10000);
    await say("Back on the entry line, on the side of SP, the scored circle begins: one full turn, to the same line.", {
      wait: false,
      aside: true,
    });
    await pause(18000);
    await say("The scored circle ends back on the entry line. The pilot circles on, and later leaves towards WP.", { wait: false, aside: true });
    await pause(10000);
    await camera("auto");

    // ── The result ──
    const after = new Date(Date.parse(flown.busy_window.end) + 15 * 60 * 1000).toISOString();
    await startHidden();
    await page.goto(`/competition-map/${contestId}/${taskId}?mode=playback&speed=4&time=${encodeURIComponent(after)}`);
    await page.locator(".leaflet-container").waitFor();
    await page.getByText(/Downloading data/).waitFor({ state: "hidden", timeout: 60000 });
    await page.getByRole("button", { name: "Hide the ranking panel" }).click();
    await page.waitForTimeout(1500);
    await endHidden();
    await chapter("The result");
    await camera("wide");
    await narrate(
      "{Here are all three circles}. Red and green go round CM. The third pilot, in blue, circled a point well past it.",
      async () => {
        await highlight(page.locator(".leaflet-container"), { durationMs: 4000 });
      },
    );
    await pause(2000);
    await camera("auto");
    const row = (name: string) => page.locator("tbody tr", { hasText: name });
    const dialog = page.locator("dialog[open]");
    const wp = dialog.locator("tr", { hasText: "circle exit passed" });
    const open = async (name: string) => {
      await row(name).getByText("Actions").click();
      await page.getByRole("button", { name: "View / remove penalties" }).click();
      await wp.waitFor();
    };
    const close = async () => {
      await dialog.getByRole("button", { name: "✕" }).click();
      await dialog.waitFor({ state: "hidden" });
      await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
      await page.mouse.move(1750, 950);
    };
    await startHidden();
    await page.goto(`/mission-dashboard/${contestId}/task/${taskId}`);
    await row("Wanda Windsock").waitFor();
    await open(flown.contestants[0].name);
    await page.waitForTimeout(1000);
    await endHidden();
    await narrate("The organiser finds each score log on the task page, under {View and remove penalties}.", async () => {
      await highlight(dialog.locator(".modal-box"), { durationMs: 3500 });
    });
    await narrate("The first pilot: {Rmin four hundred and ninety-nine metres, Rmax five hundred}.", async () => {
      await highlight(wp, { durationMs: 4500 });
    });
    await say("That is two hundred and forty-nine points of two hundred and fifty.", { aside: true });
    await close();
    await narrate("{The second pilot's radius} ran from four hundred and fifty to five hundred and fifty metres.", async () => {
      await open(flown.contestants[1].name);
      await highlight(wp, { durationMs: 4500 });
    });
    await say("Rmin over Rmax is nought point eight two, which gives a hundred and fifty-nine points.", { aside: true });
    await close();
    await narrate("{The third pilot} flew a good circle, but CM was outside it.", async () => {
      await open(flown.contestants[2].name);
    });
    await narrate("{That costs the whole score}: nought.", async () => {
      await highlight(dialog.locator("tr", { hasText: "CM outside" }), { durationMs: 4500 });
    });
    await close();
    await say(
      "One thing to know: the live map's ranking does not yet take the circle's score from the log, and shows two hundred and fifty for the second pilot. That is a fault, and it is reported.",
      { aside: true },
    );
    await say("That is task 2.A7: over SP and CM, half a turn to the left, and one full circle, as round as you can fly it.", {
      aside: true,
    });
  },
});

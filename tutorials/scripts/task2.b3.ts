import { defineTutorial } from "../src/runner/tutorial";

const ROUTE = "Task 2.B3 Duration";
const CONTEST = "Starmoen Training Day";

// Hamar Stafsberg airfield, runway 15/33, at zoom 15. The landing area is a rectangle round the runway; the take-off gate
// crosses the runway a quarter from its north-west end and the landing gate a quarter from its south-east end, so that the
// generated pilots take off towards the south-east and land towards the north-west, both inside the area.
const VIEW = [60.818, 11.068, 15] as const;
const AREA = [
  [60.82366, 11.06444],
  [60.81523, 11.07431],
  [60.81398, 11.06984],
  [60.8224, 11.05998],
] as const;
const TAKEOFF = [
  [60.82111, 11.06667],
  [60.82019, 11.06332],
] as const;
const LANDING = [
  [60.81744, 11.07096],
  [60.81652, 11.06761],
] as const;
// The second pilot stays in the air this many minutes; the first flies the generator's ten
const SHORT_MINUTES = "6";

// Take-off and landing (UTC, epoch ms) of each contestant of the task, from the contestants' own data
const flightTimes = async (contestId: number, taskId: number): Promise<Record<number, { takeoff: number }>> =>
  page.evaluate(
    async ([contest, task]) => {
      const response = await fetch(`/api/v1/contests/${contest}/navigationtasks/${task}/contestants/`);
      const contestants: any[] = await response.json();
      return Object.fromEntries(contestants.map((c) => [c.id, { takeoff: new Date(c.takeoff_time).getTime() }]));
    },
    [contestId, taskId] as const,
  );

export default defineTutorial({
  title: "Task 2.B3 Duration",
  subtitle: "Draw the landing area and the gates, make the task, and see how three flights are scored by their time in the air.",
  series: "Route creation",
  next: "",
  description: [
    "In the duration task (CIMA task 2.B3) the pilot flies for as long as possible on a limited amount of fuel, and lands " +
      "in the specified area. There is no route and nothing to declare: the raw points are the minutes in the air, and the " +
      "longest flight of the task gets the task value, 1000 points. Every other pilot gets the same share of it as their " +
      "time is of the longest. Landing outside the area costs half of the task score.",
    "This tutorial is for contest organisers, and useful for pilots who want to see what is expected of them. It draws the " +
      "landing area and the optional take-off and landing gates in the route editor of Air Sports Live Tracking, makes the " +
      "task and shows its rules in the scorecard and on the flight order. Three generated pilots then fly it: one for ten " +
      "minutes, one for six, and one for ten who stops beyond the landing area. The video shows what each of them scores and why.",
    "The take-off and landing gates are optional, but with them the time in the air is measured exactly.",
  ],
  learn: [
    "Draw the duration landing area with the route editor's guide",
    "Add a take-off gate and a landing gate, and know what they change",
    "Create the 2.B3 task and find the landing area penalty in its scorecard",
    "Read the rules on the flight order",
    "Follow the flights on the live map and understand each pilot's score",
  ],
  links: [
    { label: "Route editor", url: "/routeeditor/" },
    { label: "CIMA task guide, 2.B3 duration", url: "airsports.no/docs/11_CIMA_Task_Guide" },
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
      "This tutorial builds a route for task 2.B3, duration. Then it makes the task, and follows three scored flights.",
      { aside: true },
    );

    // ── The landing area ──
    await chapter("The landing area");
    await narrate("Choose {2.B3, duration}.", async () => {
      await page.getByRole("button", { name: /^2\.B3 Duration/ }).click();
    });
    await map.view(...VIEW);
    await say("A duration task has no route to follow. The pilot flies as long as possible, and lands in a given area.", {
      aside: true,
    });
    await narrate("So the guide asks for {one thing}: the landing area.", async () => {
      await highlight(page.locator('[data-step="landing_area"]'), { durationMs: 2500 });
    });
    await narrate("Its tool is on. {Click the first corner} of the area.", async () => {
      await map.click(...AREA[0]);
    });
    await narrate("Then {the others}, round the runway.", async () => {
      await map.click(...AREA[1]);
      await map.click(...AREA[2]);
      await map.click(...AREA[3]);
    });
    await narrate("{Click the first corner again} to close it.", async () => {
      await map.click(...AREA[0]);
    });
    await say("The green area is where the aircraft must come to rest.", { aside: true });

    // ── Take-off and landing gates ──
    await chapter("Take-off and landing gates");
    await narrate("{The two gates} are optional.", async () => {
      await highlight(page.getByText("Optional steps", { exact: true }).locator("xpath=.."), { durationMs: 3000 });
    });
    await say(
      "Without them, take-off and landing are worked out from the aircraft's speed. With them, the time in the air is measured exactly.",
      { aside: true },
    );
    await narrate("Press {Place gate} for the take-off gate.", async () => {
      await page.locator('[data-step="takeoff_gate"]').getByRole("button", { name: "Place gate" }).click();
    });
    await narrate("Click {one end of the line} across the runway.", async () => {
      await map.click(...TAKEOFF[0]);
    });
    await narrate("Then {the other}. The clock starts when the aircraft crosses it.", async () => {
      await map.click(...TAKEOFF[1]);
    });
    await narrate("{The landing gate} is placed the same way.", async () => {
      await page.locator('[data-step="landing_gate"]').getByRole("button", { name: "Place gate" }).click();
    });
    await narrate("{Click its two ends}. The clock stops when the aircraft crosses it on landing.", async () => {
      await map.click(...LANDING[0]);
      await map.click(...LANDING[1]);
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
    // Saving a route without a route path queues its thumbnail. A development Celery worker started before #908 still draws it for
    // the whole world and blocks every later task: stop it (harmless where the worker is up to date)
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
    await narrate("{Choose 2.B3}.", async () => {
      await page.getByRole("combobox", { name: "Task type Choose a task type" }).click();
      await page.locator(".my-react-select__option").getByText("2.B3 Duration", { exact: true }).click();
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
      "It gets the {CIMA Duration scorecard}. The longest flight gets a thousand, and every other pilot a share of that.",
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
    await say("Nothing is declared in 2.B3. How long to fly is the pilot's own decision, in the air.", { aside: true });

    // ── The scorecard ──
    await chapter("The scorecard");
    await narrate("The rules are explained {in the scorecard}.", async () => {
      await page.getByRole("link", { name: "Scorecard" }).click();
    });
    await page.getByRole("button", { name: /^Duration/ }).waitFor();
    const made = page.getByText(/raw points are made of/);
    await narrate("{The raw points are the time in the air}, from take-off to landing.", async () => {
      await highlight(made.locator("xpath=following-sibling::ul[1]"), { durationMs: 4000 });
    });
    await say("One point for each minute. The longest flight of the task sets the scale.", { aside: true });
    const percent = page.getByText("Percentage penalties", { exact: true });
    await narrate("{Landing outside the area} costs half of the task score.", async () => {
      await highlight(percent.locator("xpath=following-sibling::ul[1]"), { durationMs: 4500 });
    });
    const duration = page.locator(".card").filter({ has: page.locator("h3", { hasText: /^Duration/ }) });
    await narrate("You can change that under {Duration}.", async () => {
      await duration.scrollIntoViewIfNeeded();
      await page.getByRole("button", { name: /^Duration/ }).click();
    });
    await narrate("Then {Advanced}.", async () => {
      await duration.locator('.collapse > input[type="checkbox"]').check();
    });
    const landingPenalty = page.locator("#duration_landing_area_penalty_percent").locator("xpath=..");
    await narrate("{The landing outside the area penalty}, in percent. The catalogue leaves the amount to the briefing.", async () => {
      await landingPenalty.scrollIntoViewIfNeeded();
      await highlight(landingPenalty, { durationMs: 4500 });
    });

    // ── Hidden: three fictional pilots fly the task ──
    await startHidden();
    // The first flies the generator's ten minutes and lands in the area, the second only six, the third ten but comes to rest beyond
    // the area. Close take-offs put all three in the air together.
    const flown = await backend("tutorial_flights", [
      "--owner", account.email, "--task", ROUTE, "--contest", CONTEST, "--flights", "3",
      "--recipe", "paths", "--paths", `airborne:${SHORT_MINUTES};landing:outside`, "--spacing-seconds", "40-60", "--json",
    ]);
    const contestId: number = flown.contest.id;
    const taskId: number = flown.task.id;
    const ids: number[] = flown.contestants.map((c: any) => c.id);
    const names: string[] = flown.contestants.map((c: any) => c.name);
    const times = await flightTimes(contestId, taskId);
    // Made in the command's own process, like task2.b2: a development Celery worker started before #908 may not make it
    await backend("tutorial_flight_order", ["--owner", account.email, "--contestant", String(ids[0]), "--json"], { timeoutMs: 180000 });
    const flightOrderPath = await flightOrder(taskId, ids[0], { saveTo: "out/findings/task2.b3-fo.pdf" });
    await showPdf(flightOrderPath, { width: 0.7, pages: [1, 2] });
    await page.waitForTimeout(1000);
    await endHidden();

    // ── The flight order ──
    await chapter("The flight order");
    await say("Each pilot gets a flight order.", { aside: true });
    await narrate("Its {rules box} says what the pilot must do, and what landing outside the area costs.", async () => {
      await zoomPdf(1, { y: 0.41, height: 0.38, x: 0.03, width: 0.94 });
    });
    await pause(1500);
    await narrate("{The points} are the two gates, with the take-off time.", async () => {
      await zoomPdf(2, { y: 0.02, height: 0.1, x: 0.03, width: 0.5 });
    });
    await pause(1500);

    // ── The flights ──
    // The live map does not find a 2.B3 route on its own (it opens over London, finding 2026-12-28): following a pilot for a moment
    // brings it to Hamar, then the selection is cleared and the map set to zoom 12 with the airfield low on the left, so that the
    // flights out to the north-east fit.
    const aceTakeoff = times[ids[0]].takeoff;
    const start = new Date(aceTakeoff - 25 * 1000).toISOString();
    // The metric line of the map's scale says the zoom: 1 km at zoom 12, 500 m at 13, 300 m at 14, 200 m at 15 (at this latitude)
    const scale = page.locator(".leaflet-control-scale-line").filter({ hasText: /^\s*\d+(\.\d+)? k?m\s*$/ });
    const metres = async () => {
      const text = ((await scale.textContent()) ?? "").trim();
      return parseFloat(text) * (/km/.test(text) ? 1000 : 1);
    };
    const zoomTo = async (target: number) => {
      for (let i = 0; i < 6; i++) {
        const now = await metres();
        if (now === target) return;
        await page.locator(".leaflet-container").focus();
        await page.keyboard.press(now < target ? "Minus" : "Equal");
        await page.waitForTimeout(900);
      }
      throw new Error(`The map's scale did not come to ${target} m`);
    };
    await startHidden();
    await page.goto(`/competition-map/${contestId}/${taskId}?mode=playback&speed=10&time=${encodeURIComponent(start)}&contestant=${ids[0]}`);
    await page.locator(".leaflet-container").waitFor();
    await page.getByText(/Downloading data/).waitFor({ state: "hidden", timeout: 60000 });
    await page.waitForTimeout(800);
    await page.getByRole("button", { name: "Play", exact: true }).click();
    await page.waitForTimeout(1000);
    await page.getByRole("button", { name: "Pause", exact: true }).click();
    await page.getByRole("button", { name: "Clear" }).click();
    await page.waitForTimeout(800);
    await zoomTo(1000);
    // Ace Demo stands at the map's centre: move the airfield to the lower left
    await page.mouse.move(1136, 541);
    await page.mouse.down();
    await page.mouse.move(968, 680, { steps: 8 });
    await page.mouse.move(800, 820, { steps: 8 });
    await page.mouse.up();
    // Following moved the replay clock on: set it to just before Ace Demo's take-off (the slider is a React range input)
    await page.getByRole("slider", { name: "Replay time" }).evaluate((element, time) => {
      const input = element as HTMLInputElement;
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, String(time));
      input.dispatchEvent(new Event("input", { bubbles: true }));
      input.dispatchEvent(new Event("change", { bubbles: true }));
    }, aceTakeoff - 12 * 1000);
    await page.waitForTimeout(1500);
    await endHidden();
    await chapter("The flights");
    await camera("wide");
    await narrate(
      "Press {Play}. Ace Demo, in red, crosses the take-off gate, and his time starts.",
      async () => {
        await page.getByRole("button", { name: "Play", exact: true }).click();
      },
      { wait: false },
    );
    await pause(5000);
    await say("Chuck the Pilot, in green, and Wanda Windsock, in blue, take off after him.", { wait: false, aside: true });
    await pause(13000);
    await say("Where they fly does not matter in 2.B3. Only the time in the air counts.", { wait: false, aside: true });
    await pause(22000);
    await say("Chuck the Pilot lands after six minutes. For now, his is the best flight.", { wait: false, aside: true });
    await pause(20000);
    await say("Ace Demo lands after ten minutes. Chuck's score drops to six hundred.", { wait: false, aside: true });
    await pause(9000);
    await say("Wanda Windsock also flies ten minutes, but rolls on beyond the landing area.", { wait: false, aside: true });
    await pause(9000);
    await camera("auto");

    // ── The result ──
    await startHidden();
    await page.getByRole("button", { name: "Pause", exact: true }).click().catch(() => {});
    // The airfield to the centre, three steps closer
    await page.mouse.move(800, 820);
    await page.mouse.down();
    await page.mouse.move(968, 680, { steps: 8 });
    await page.mouse.move(1136, 541, { steps: 8 });
    await page.mouse.up();
    await zoomTo(200);
    await page.waitForTimeout(1500);
    await endHidden();
    await chapter("The result");
    await narrate("{The ranking}: a thousand for the longest flight, six hundred for six minutes of ten.", async () => {
      await highlight(page.getByRole("list", { name: "Ranking" }), { durationMs: 4500 });
    });
    await say("Close to the airfield: Wanda's track, in blue, runs on beyond the green area.", { aside: true });
    await pause(1500);
    const summary = page.getByText(/of best/).locator("xpath=..");
    await startHidden();
    await page.getByRole("list", { name: "Ranking" }).getByRole("button", { name: new RegExp(names[2]) }).click();
    await page.getByText(/landed outside/i).waitFor();
    await page.waitForTimeout(1500);
    await endHidden();
    const airborne = page.getByText(/^Airborne for/i).first();
    await narrate("{Wanda Windsock's log}: ten raw points, one for each minute in the air.", async () => {
      await highlight(airborne.locator("xpath=../.."), { durationMs: 4000 });
    });
    await narrate("{Landing outside the area} takes half of her task score.", async () => {
      await highlight(page.getByText(/landed outside/i).locator("xpath=../.."), { durationMs: 4000 });
    });
    await narrate("{Ten of the best ten} gives a thousand, and the penalty leaves five hundred.", async () => {
      await highlight(summary, { durationMs: 4000 });
    });
    await say(
      "That is task 2.B3: fly as long as you can, and come to rest inside the area.",
      { aside: true },
    );
  },
});

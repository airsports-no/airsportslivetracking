import { defineTutorial } from "../src/runner/tutorial";

const ROUTE = "Task 2.B2 Limited fuel turnpoint hunt";
const CONTEST = "Starmoen Training Day";

// The layout of task2.a6 (no route path): three compulsory timed points and three catalogue targets near Starmoen, all below the
// toolbar and the banner at zoom 12 around VIEW. The shortest round of the compulsory points is CP1, CP2, CP3 (clockwise).
const VIEW = [60.805, 11.225, 12] as const;
const CP1 = [60.765, 11.11] as const;
const CP2 = [60.84, 11.19] as const;
const CP3 = [60.785, 11.33] as const;
const TP1 = [60.805, 11.12] as const;
const TP2 = [60.852, 11.27] as const;
const TP3 = [60.82, 11.335] as const;
// What each target is worth: a perfect flight is 3 x 200 + 400 = 1000 raw points
const VALUES: [readonly [number, number], string][] = [
  [TP1, "100"],
  [TP2, "100"],
  [TP3, "200"],
];
// The third pilot declares this fuel endurance (minutes after take-off), shorter than the round
const FUEL_MINUTES = "12";

export default defineTutorial({
  title: "Task 2.B2 Limited fuel turnpoint hunt",
  subtitle: "Place the points, make the task, and see why the order is free and what a declared fuel endurance costs.",
  series: "Route creation",
  next: "",
  description: [
    "The limited fuel turnpoint hunt (CIMA task 2.B2) is the turnpoint hunt on a limited amount of fuel. There is no route " +
      "to follow: the organiser places three compulsory points, each a time gate, and targets worth points. The points may be " +
      "flown in any order and in either direction, and there is no sequence bonus. The declaration is optional: times for the compulsory points and the " +
      "fuel endurance. Every gate crossed after the declared endurance costs a penalty.",
    "This tutorial is for contest organisers, and useful for pilots who want to see what is expected of them. It places the " +
      "points in the route editor of Air Sports Live Tracking, gives each target its value, makes the task and shows the fuel " +
      "penalty in the scorecard. It then shows a pilot's declaration and flight order, and three generated pilots: one flying " +
      "the round clockwise, one the other way round, and one who runs past the fuel endurance declared. The video shows what " +
      "each of them scores and why.",
  ],
  learn: [
    "Place the three compulsory points and the targets with the route editor's guide",
    "Create the 2.B2 task and find the fuel deadline penalty in its scorecard",
    "See what a pilot may declare: the times and the fuel endurance",
    "Read the flight order of a hunt",
    "Follow the hunt on the live map and understand each pilot's score",
  ],
  links: [
    { label: "Route editor", url: "/routeeditor/" },
    { label: "CIMA task guide, 2.B2 limited fuel turnpoint hunt", url: "airsports.no/docs/11_CIMA_Task_Guide" },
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
      "This tutorial builds a route for task 2.B2, the limited fuel turnpoint hunt, makes the task, and follows three scored flights.",
      { aside: true },
    );

    // ── The points ──
    await chapter("The points");
    await narrate("Choose {2.B2, limited fuel turnpoint hunt}.", async () => {
      await page.getByRole("button", { name: /^2\.B2 Limited fuel turnpoint hunt/ }).click();
    });
    await map.view(...VIEW);
    await say("The route is the same as for 2.A6: no route path, three compulsory points, and targets.", { aside: true });
    await narrate("Click {the first compulsory point}.", async () => {
      await map.click(...CP1);
    });
    await narrate("Then {the second}.", async () => {
      await map.click(...CP2);
    });
    await narrate("And {the third}. They are named CP1, CP2 and CP3.", async () => {
      await map.click(...CP3);
    });
    await narrate("{The guide moves on} to the targets. Here we place three.", async () => {
      await map.click(...TP1);
      await map.click(...TP2);
      await map.click(...TP3);
    });
    await page.keyboard.press("Escape");

    // ── Target values ──
    await chapter("Target values");
    const score = page.getByPlaceholder("Optional");
    await narrate("A target earns nothing without a value. {Click the first one}.", async () => {
      await map.click(...VALUES[0][0]);
    });
    await narrate("Type its {Score Value}: a hundred points.", async () => {
      await score.fill(VALUES[0][1]);
    });
    await page.locator('button[title="Close"]').click();
    await narrate("{The second} is worth a hundred as well.", async () => {
      await map.click(...VALUES[1][0]);
      await score.fill(VALUES[1][1]);
    });
    await page.locator('button[title="Close"]').click();
    await narrate("{The third}, two hundred.", async () => {
      await map.click(...VALUES[2][0]);
      await score.fill(VALUES[2][1]);
    });
    await page.locator('button[title="Close"]').click();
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
    await narrate("{Choose 2.B2}.", async () => {
      await page.getByRole("combobox", { name: "Task type Choose a task type" }).click();
      await page.locator(".my-react-select__option").getByText("2.B2 Limited fuel turnpoint hunt", { exact: true }).click();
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
      "It gets the {CIMA scorecard}: the best pilot gets a thousand, and every other pilot a share of that.",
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

    // ── The scorecard ──
    await chapter("The scorecard");
    await narrate("Open {the scorecard}.", async () => {
      await page.getByRole("link", { name: "Scorecard" }).click();
    });
    await page.getByRole("button", { name: /^Duration/ }).waitFor();
    const rules = page.getByText(/may be flown in any order/);
    await narrate("Its explanation says what differs from 2.A6: {the points may be flown in any order and direction}.", async () => {
      await rules.evaluate((el) => el.scrollIntoView({ block: "center" }));
      await highlight(rules, { durationMs: 4000 });
    });
    await say("There is no sequence bonus. The order of the round is the pilot's own choice.", { aside: true });
    const duration = page.locator(".card").filter({ has: page.locator("h3", { hasText: /^Duration/ }) });
    await narrate("Open {Duration}.", async () => {
      await page.getByRole("button", { name: /^Duration/ }).click();
    });
    await narrate("Then {Advanced}.", async () => {
      await duration.locator('.collapse > input[type="checkbox"]').check();
    });
    const field = (id: string) => page.locator(`#${id}`).locator("xpath=..");
    await narrate("Each {compulsory point} is worth two hundred, as in 2.A6.", async () => {
      await highlight(field("turnpoint_hunt_time_gate_value"), { durationMs: 3500 });
    });
    const fuel = page.locator("#fuel_deadline_penalty");
    await narrate("New is the {Fuel deadline penalty}: a hundred points for each gate crossed after the declared endurance.", async () => {
      await fuel.scrollIntoViewIfNeeded();
      await highlight(field("fuel_deadline_penalty"), { durationMs: 4500 });
    });

    // ── Hidden: three fictional pilots fly the task ──
    await startHidden();
    // All three fly the three targets. The first flies clockwise, the second the other way round, the third clockwise with a declared
    // fuel endurance shorter than the round. Each declares the sequence it flies: without one the site lays the targets' gate lines
    // along its own list of points, and TP 1's lies along the track (finding 2026-12-28). Close take-offs put two in the air together.
    const flown = await backend("tutorial_flights", [
      "--owner", account.email, "--task", ROUTE, "--contest", CONTEST, "--flights", "3",
      "--recipe", "clean", "--targets", "TP 1,TP 2,TP 3", "--declare-sequence", "--reverse-gates", "2",
      "--fuel-endurance", `3:${FUEL_MINUTES}`, "--spacing-seconds", "40-60", "--json",
    ]);
    const contestId: number = flown.contest.id;
    const taskId: number = flown.task.id;
    const ids: number[] = flown.contestants.map((c: any) => c.id);
    const names: string[] = flown.contestants.map((c: any) => c.name);
    await page.goto(`/declaration/${ids[2]}`);
    await page.getByRole("heading", { name: "Times", exact: true }).waitFor();
    await page.waitForTimeout(800);
    await endHidden();

    // ── The declaration ──
    await chapter("The declaration");
    await say("Before take-off a pilot may make a declaration on this page, made for a phone. In 2.B2 it is optional.", {
      aside: true,
    });
    const times = page.locator(".card", { has: page.getByRole("heading", { name: "Times", exact: true }) });
    await narrate("The pilot can give {a time for each compulsory point}, in minutes and seconds after the start.", async () => {
      await highlight(times, { label: "Declared times", durationMs: 4500 });
    });
    await say("A compulsory point without a declared time earns its value without a timing penalty.", { aside: true });
    const order = page.locator(".card", { has: page.getByRole("heading", { name: "Your targets, in order" }) });
    await narrate("{The order of the targets} is only the pilot's plan.", async () => {
      await order.evaluate((el) => el.scrollIntoView({ block: "start" }));
      await highlight(order, { label: "A plan, not a rule", durationMs: 4000 });
    });
    const fuelCard = page.locator(".card", { hasText: "Fuel endurance (optional)" });
    await narrate(`And {the fuel endurance}: how many minutes the pilot can fly. This pilot declared ${FUEL_MINUTES}.`, async () => {
      await fuelCard.evaluate((el) => el.scrollIntoView({ block: "center" }));
      await highlight(fuelCard, { label: "Fuel endurance", durationMs: 4500 });
    });

    // ── The flight order ──
    await startHidden();
    // Made in the command's own process: a development Celery worker started before #908 cannot make a hunt's flight order
    await backend("tutorial_flight_order", ["--owner", account.email, "--contestant", String(ids[2]), "--json"], { timeoutMs: 180000 });
    const flightOrderPath = await flightOrder(taskId, ids[2], { saveTo: "out/findings/task2.b2-fo.pdf" });
    await showPdf(flightOrderPath, { width: 0.7, pages: [3, 4] });
    await page.waitForTimeout(1000);
    await endHidden();
    await chapter("The flight order");
    await say("The flight order of a hunt has no leg times. It lists the points of the pilot's round.", { aside: true });
    await narrate("{Each point}, with its distance and what it is worth, and the declared times.", async () => {
      await zoomPdf(3, { y: 0.02, height: 0.2 });
    });
    await narrate("Under it, {the declared fuel endurance}, and the clock time after which each gate costs a hundred.", async () => {
      await zoomPdf(3, { y: 0.17, height: 0.1 });
    });
    await zoomPdf(4, { y: 0.28, height: 0.36, x: 0.2, width: 0.65 });
    await say("The map shows the round, with the points and the minute marks.", { wait: false, aside: true });
    await pause(4500);

    // ── The hunt ──
    // Nobody selected: every track is drawn. The replay starts with the first pilot just before CP1 and the second just before CP3.
    await startHidden();
    const busyStart = new Date(Date.parse(flown.busy_window.start) - 5 * 1000).toISOString();
    await page.goto(`/competition-map/${contestId}/${taskId}?mode=playback&speed=10&time=${encodeURIComponent(busyStart)}`);
    await page.locator(".leaflet-container").waitFor();
    await page.getByText(/Downloading data/).waitFor({ state: "hidden", timeout: 60000 });
    // Nobody selected, the map fits the targets only: one wheel step out shows the compulsory points too
    await page.mouse.move(1130, 540);
    await page.mouse.wheel(0, 120);
    await page.waitForTimeout(1500);
    await endHidden();
    await chapter("The hunt");
    await camera("wide");
    await narrate(
      "Press {Play}. Ace Demo, in red, starts at CP1 and flies the round clockwise.",
      async () => {
        await page.getByRole("button", { name: "Play", exact: true }).click();
      },
      { wait: false },
    );
    await pause(6000);
    await say("Chuck the Pilot, in green, starts at CP3 and flies it the other way round.", { wait: false, aside: true });
    await pause(20000);
    await say("They collect TP 2 within seconds of each other, from opposite sides.", { wait: false, aside: true });
    await pause(26000);
    await say("Wanda Windsock, in blue, is slower. Twelve minutes after take-off, on the way to TP 3, her fuel endurance runs out.", {
      wait: false,
      aside: true,
    });
    await pause(20000);
    await camera("auto");

    // ── The result ──
    const after = new Date(Date.parse(flown.busy_window.end) + 15 * 60 * 1000).toISOString();
    const gates = page.locator("table", { has: page.getByRole("columnheader", { name: "Required" }) });
    const summary = page.getByText(/of best/).locator("xpath=..");
    const choose = async (index: number) => {
      // The Ranking tab exists once a pilot is selected
      const tab = page.getByRole("tab", { name: "Ranking", exact: true });
      if (await tab.isVisible()) await tab.click();
      await page.getByRole("list", { name: "Ranking" }).getByRole("button", { name: new RegExp(names[index]) }).click();
    };
    await startHidden();
    // Nobody selected, after every landing: the ranking shows the final scores
    await page.goto(`/competition-map/${contestId}/${taskId}?mode=playback&speed=8&time=${encodeURIComponent(after)}`);
    await page.locator(".leaflet-container").waitFor();
    await page.getByText(/Downloading data/).waitFor({ state: "hidden", timeout: 60000 });
    await page.waitForTimeout(1500);
    await endHidden();
    await chapter("The result");
    await narrate("{The ranking}: the first two pilots both have the full thousand.", async () => {
      await highlight(page.getByRole("list", { name: "Ranking" }), { durationMs: 4000 });
    });
    // Selecting a pilot sets the replay clock to that pilot's landing, so the ranking shows the others' scores at that moment: the
    // switches are hidden
    await startHidden();
    await choose(0);
    await gates.waitFor();
    await page.waitForTimeout(1500);
    await endHidden();
    await narrate("{Ace Demo's} gate table: every compulsory point on time, every target collected.", async () => {
      await highlight(gates, { durationMs: 4500 });
    });
    await startHidden();
    await choose(1);
    await gates.waitFor();
    await page.waitForTimeout(1500);
    await endHidden();
    await narrate("{Chuck the Pilot} has the same rows, at other times.", async () => {
      await highlight(gates, { durationMs: 3500 });
    });
    await narrate("{Flown the other way round}, it is the same thousand.", async () => {
      await highlight(summary, { durationMs: 3500 });
    });
    await startHidden();
    await choose(2);
    await gates.waitFor();
    await page.waitForTimeout(1500);
    await endHidden();
    await narrate("{Wanda Windsock} also collected every point.", async () => {
      await highlight(gates, { durationMs: 3500 });
    });
    const fuelEntries = page.getByText(/fuel endurance exceeded/i);
    await narrate("But {TP 3 and CP3} came after her declared endurance: a hundred points each.", async () => {
      await fuelEntries.first().evaluate((el) => el.scrollIntoView({ block: "center" }));
      await highlight(fuelEntries.first().locator("xpath=../.."), { durationMs: 4000 });
    });
    await narrate("That leaves {800 of 1000}, and a score of 800.", async () => {
      await highlight(summary, { durationMs: 3500 });
    });
    await say(
      "That is task 2.B2: the points in any order, every target worth its value, and a fuel endurance to keep to.",
      { aside: true },
    );
  },
});

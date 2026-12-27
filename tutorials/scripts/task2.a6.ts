import { defineTutorial } from "../src/runner/tutorial";

const ROUTE = "Task 2.A6 Turnpoint hunt";
const CONTEST = "Starmoen Training Day";

// No route path: three compulsory timed points and three catalogue targets near Starmoen, all below the toolbar and the banner at
// zoom 12 around VIEW. CP1 to CP3 is the longest side, so the shortest order of the compulsory points is CP1, CP2, CP3, and the
// generated pilots declare the clockwise round CP1, TP 1, CP2, TP 2, TP 3, CP3.
const VIEW = [60.805, 11.225, 12] as const;
const CP1 = [60.765, 11.11] as const;
const CP2 = [60.84, 11.19] as const;
const CP3 = [60.785, 11.33] as const;
const TP1 = [60.805, 11.12] as const;
const TP2 = [60.852, 11.27] as const;
const TP3 = [60.82, 11.335] as const;
// What each target is worth, and the sequence bonus set in the scorecard: a perfect flight is 3 x 200 + 400 + 250 = 1250
const VALUES: [readonly [number, number], string][] = [
  [TP1, "100"],
  [TP2, "100"],
  [TP3, "200"],
];
const BONUS = "250";

export default defineTutorial({
  title: "Task 2.A6 Turnpoint hunt",
  subtitle: "Place the compulsory points and the targets, make the task, set the sequence bonus, and follow three flights.",
  series: "Route creation",
  next: "",
  description: [
    "In a turnpoint hunt (CIMA task 2.A6) there is no route to follow. The organiser places three compulsory points, each a " +
      "time gate, and a set of targets worth points. Before take-off the pilot declares a time for each compulsory point and the " +
      "order in which the points will be flown. A pilot earns the value of every target crossed, up to 200 points at each " +
      "compulsory point, and a bonus for flying exactly the declared order.",
    "This tutorial is for contest organisers, and useful for pilots who want to see what is expected of them. It places the " +
      "points in the route editor of Air Sports Live Tracking, gives each target its value, makes the task and sets the sequence " +
      "bonus in the scorecard. It then shows a pilot's declaration, and three generated pilots flying the hunt: one perfectly, one " +
      "late at a compulsory point and one who leaves out a declared target. The video shows what each of them scores and why.",
  ],
  learn: [
    "Place the three compulsory points and the targets with the route editor's guide",
    "Give each target its score value",
    "Create the 2.A6 task and set the sequence bonus in its scorecard",
    "See what a pilot declares: the times and the order of the points",
    "Follow the hunt on the live map and understand each pilot's score",
  ],
  links: [
    { label: "Route editor", url: "/routeeditor/" },
    { label: "CIMA task guide, 2.A6 turnpoint hunt", url: "airsports.no/docs/11_CIMA_Task_Guide" },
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
      "This tutorial builds a route for task 2.A6, the turnpoint hunt. Then it makes the task, and follows it to three scored flights.",
      { aside: true },
    );

    // ── Choose the task ──
    await chapter("Choose the task");
    await say("A new route starts with a question: what is this route for?", { aside: true });
    await narrate("Choose {2.A6, turnpoint hunt}.", async () => {
      await page.getByRole("button", { name: /^2\.A6 Turnpoint hunt/ }).click();
    });
    await map.view(...VIEW);
    await say("A hunt has no route to follow. The pilot plans the way between the points.", { aside: true });
    await narrate("The guide asks for {three compulsory points}, each a time gate.", async () => {
      await highlight(page.locator('[data-step="known_time_gate"]'), { label: "Step 1: exactly three", durationMs: 3500 });
    });
    await narrate("Then for {targets}: catalogue turn points that the pilot may collect.", async () => {
      await highlight(page.locator('[data-step="catalogue_turnpoint"]'), { label: "Step 2: at least one", durationMs: 3500 });
    });

    // ── Compulsory points ──
    await chapter("Compulsory points");
    await say("The tool for the first step is already on. Each click places a timed point.", { aside: true });
    await narrate("Click {the first compulsory point}.", async () => {
      await map.click(...CP1);
    });
    await narrate("Then {the second}.", async () => {
      await map.click(...CP2);
    });
    await narrate("And {the third}. The editor names them CP1, CP2 and CP3.", async () => {
      await map.click(...CP3);
    });
    await say(
      "Each pilot declares the time at these points before take-off. Each one crossed is worth up to two hundred points.",
      { aside: true },
    );

    // ── Targets ──
    await chapter("Targets");
    await narrate("With three points placed, {the guide moves on} to the targets.", async () => {
      await highlight(page.locator('[data-step="catalogue_turnpoint"]'), { durationMs: 3000 });
    });
    await narrate("Click {the targets} on the map. Here we place three.", async () => {
      await map.click(...TP1);
      await map.click(...TP2);
      await map.click(...TP3);
    });
    await page.keyboard.press("Escape");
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
    await narrate("{Choose 2.A6}.", async () => {
      await page.getByRole("combobox", { name: "Task type Choose a task type" }).click();
      await page.locator(".my-react-select__option").getByText("2.A6 Turnpoint hunt", { exact: true }).click();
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

    // ── The sequence bonus ──
    await chapter("The sequence bonus");
    await narrate("The bonus for flying the declared order is {in the scorecard}.", async () => {
      await page.getByRole("link", { name: "Scorecard" }).click();
    });
    await page.getByRole("button", { name: /^Duration/ }).waitFor();
    await say("It is nothing until you give it a value.", { aside: true });
    // The card's heading gets a marker once a value differs from the standard scorecard: match its start only
    const duration = page.locator(".card").filter({ has: page.locator("h3", { hasText: /^Duration/ }) });
    await narrate("Open {Duration}.", async () => {
      await page.getByRole("button", { name: /^Duration/ }).click();
    });
    await narrate("Then {Advanced}.", async () => {
      await duration.locator('.collapse > input[type="checkbox"]').check();
    });
    const field = (id: string) => page.locator(`#${id}`).locator("xpath=..");
    await narrate(
      "Here are {the tolerance} of ten seconds at a compulsory point, ten points for each second beyond it, and {the two hundred} the point is worth.",
      async () => {
        await highlight(field("compulsory_timing_tolerance_seconds"), { durationMs: 2500 });
        await highlight(field("turnpoint_hunt_time_gate_value"), { durationMs: 2500 });
      },
    );
    const bonus = page.locator("#turnpoint_hunt_sequence_bonus");
    await narrate("Further down, set the {Turnpoint hunt sequence bonus} to two hundred and fifty.", async () => {
      await bonus.scrollIntoViewIfNeeded();
      await bonus.fill(BONUS);
    });
    await narrate("{Save changes}.", async () => {
      await page.getByRole("button", { name: "Save changes" }).click();
    });
    await say("A perfect flight here is three times two hundred, four hundred for the targets, and the bonus: 1250.", {
      aside: true,
    });

    // ── Hidden: three fictional pilots fly the task ──
    await startHidden();
    // All three declare the three targets. The first flies perfectly, the second is 25 s late at CP2, the third leaves TP 3 out.
    // The live map draws #1 red, #2 green, #3 blue.
    const flown = await backend("tutorial_flights", [
      "--owner", account.email, "--task", ROUTE, "--contest", CONTEST, "--flights", "3",
      "--recipe", "paths", "--paths", "CP2:25s;TP 3:skip", "--targets", "TP 1,TP 2,TP 3", "--json",
    ]);
    const contestId: number = flown.contest.id;
    const taskId: number = flown.task.id;
    const ids: number[] = flown.contestants.map((c: any) => c.id);
    const names: string[] = flown.contestants.map((c: any) => c.name);
    await page.goto(`/declaration/${ids[0]}`);
    await page.getByRole("heading", { name: "Times", exact: true }).waitFor();
    await page.waitForTimeout(800);
    await endHidden();

    // ── The declaration ──
    await chapter("The declaration");
    await say("Before take-off, every pilot makes a declaration on this page, made for a phone. In 2.A6 it is required.", {
      aside: true,
    });
    const times = page.locator(".card", { has: page.getByRole("heading", { name: "Times", exact: true }) });
    await narrate(
      "First {a time for each compulsory point}, in minutes and seconds after the start.",
      async () => {
        await highlight(times, { label: "Declared times", durationMs: 5000 });
      },
    );
    const order = page.locator(".card", { has: page.getByRole("heading", { name: "Your targets, in order" }) });
    await narrate("Then {the targets, in the order} the pilot will fly them, between the compulsory points.", async () => {
      await order.evaluate((el) => el.scrollIntoView({ block: "start" }));
      await highlight(order, { label: "The declared sequence", durationMs: 5000 });
    });
    await say(
      "The compulsory points must come in the order of their times. Only the targets the pilot declares are scored.",
      { aside: true },
    );
    await narrate("The pilot {saves} here until take-off. You can also enter it for the pilot.", async () => {
      await highlight(page.getByRole("button", { name: /Save declaration/ }), { durationMs: 3500 });
    });

    // ── The hunt ──
    // Without autoplay: the replay waits at its start, and the first line presses Play. The map follows the selected pilot; one
    // step out shows the whole round. The side panel is hidden: in a replay its gate table shows every crossing from the start
    // (finding 2026-12-27).
    await startHidden();
    await page.goto(`/competition-map/${contestId}/${taskId}?mode=playback&speed=8&contestant=${ids[0]}`);
    await page.locator(".leaflet-container").waitFor();
    await page.getByText(/Downloading data/).waitFor({ state: "hidden", timeout: 60000 });
    await page.getByRole("button", { name: "Hide the ranking panel" }).click();
    await page.locator(".leaflet-container").focus();
    await page.keyboard.press("Minus");
    await page.waitForTimeout(1500);
    await endHidden();
    await chapter("The hunt");
    await camera("wide");
    await narrate(
      "On the live map, {replay} shows the flights. The selected pilot's declared round is drawn, with the times at the compulsory points.",
      async () => {
        await page.getByRole("button", { name: "Play", exact: true }).click();
      },
      { wait: false },
    );
    await pause(14000);
    await say("The first pilot, in red, crosses CP1 on time, then collects TP 1 on the way to CP2.", { wait: false, aside: true });
    await pause(29000);
    await say("Then TP 2, and TP 3, the target worth two hundred.", { wait: false, aside: true });
    await pause(25000);
    await say("And CP3, on time. The round flown is exactly the one declared.", { wait: false, aside: true });
    await pause(9000);
    await camera("auto");

    // ── The result ──
    const after = new Date(Date.parse(flown.busy_window.end) + 15 * 60 * 1000).toISOString();
    const gates = page.locator("table", { has: page.getByRole("columnheader", { name: "Required" }) });
    const summary = (best: string) => page.getByText(new RegExp(`of best ${best}`)).locator("xpath=..");
    const choose = async (index: number) => {
      // The Ranking tab exists once a pilot is selected
      const tab = page.getByRole("tab", { name: "Ranking", exact: true });
      if (await tab.isVisible()) await tab.click();
      await page.getByRole("list", { name: "Ranking" }).getByRole("button", { name: new RegExp(names[index]) }).click();
    };
    await startHidden();
    // The last pilot to land first: selecting a pilot limits the replay clock to that pilot's flight, and selecting another one
    // afterwards keeps that limit (finding 2026-12-27, task2.a2)
    await page.goto(`/competition-map/${contestId}/${taskId}?mode=playback&speed=8&time=${encodeURIComponent(after)}`);
    await page.locator(".leaflet-container").waitFor();
    await page.getByText(/Downloading data/).waitFor({ state: "hidden", timeout: 60000 });
    await choose(2);
    await gates.waitFor();
    await choose(0);
    await gates.waitFor();
    await page.waitForTimeout(1500);
    await endHidden();
    await chapter("The result");
    await narrate("The {first pilot's} gate table: every compulsory point on time, every target collected.", async () => {
      await highlight(gates, { durationMs: 4500 });
    });
    await narrate("{CP3's row} also holds the bonus of two hundred and fifty for the declared order.", async () => {
      await highlight(gates.locator("tr", { hasText: "CP3" }), { durationMs: 4000 });
    });
    await narrate("That is {1250 of 1250 raw points}, and the full thousand.", async () => {
      await highlight(summary("1250"), { durationMs: 3500 });
    });
    await narrate("{The second pilot} crossed CP2 twenty-five seconds late.", async () => {
      await choose(1);
    });
    await narrate("{Fifteen seconds beyond the tolerance} cost a hundred and fifty points.", async () => {
      await highlight(gates.locator("tr", { hasText: "CP2" }), { durationMs: 4000 });
    });
    await narrate("That leaves {1100}, and a score of 880.", async () => {
      await highlight(summary("1250"), { durationMs: 3500 });
    });
    await narrate("{The third pilot} declared TP 3, but left it out.", async () => {
      await choose(2);
    });
    await narrate("{TP 3} earns nothing.", async () => {
      await highlight(gates.locator("tr", { hasText: "TP 3" }), { durationMs: 3500 });
    });
    await narrate(
      "The order flown is no longer the declared one, so the bonus is lost as well: {800}, and a score of 640.",
      async () => {
        await highlight(summary("1250"), { durationMs: 4000 });
      },
    );
    await say(
      "One thing to know: the live map's ranking still shows nought for these hunt flights. That is a fault, and it is reported. The gate tables are right.",
      { aside: true },
    );
    await say(
      "That is task 2.A6: compulsory points on time, targets worth points, and a bonus for keeping to the declared order.",
      { aside: true },
    );
  },
});

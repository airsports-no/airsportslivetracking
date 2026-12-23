import { defineTutorial } from "../src/runner/tutorial";

// Everything the video creates has a fictional name only this tutorial uses, and is in cleanUp or removed by tutorial_remove_people
const CONTEST = "Birchwood Morning Cup";
const ROUTE = "Birchwood Start List Zigzag";
const TASK = "Morning precision";
// The seeded fictional contest with ten teams, found by typing its whole name
const SOURCE_CONTEST = "Starmoen Open";
// The video's own team: a seeded fictional pilot without an account (Starmoen Training Day), flying the aeroplane of an imported team
// (Wanda Windsock's), so that two teams share one aeroplane and the scheduler has to keep them apart.
const SHARING_PILOT = "Tilda Tailwheel";
const SHARED_AIRCRAFT = "LN-DM2721-3";
const SHARING_PILOT_SHORT = "Tilda";
const OTHER_SHARING_SHORT = "Windsock";
const NEW_CLUB = "Birchwood Flyers";
// The late entry added with Quick Add, left unticked in the first run
const LATE_ENTRY = "Gus Gyroscope";
// The two flights the video moves by hand
const MOVED = "Stall";
const SECOND_MOVED = "Navigator";

// The route of the other first-task videos: it saves with no warning
const VIEW = [60.8, 11.315, 12] as const;
const SP = [60.765, 11.12] as const;
const TP1 = [60.813, 11.203] as const;
const TP2 = [60.7815, 11.315] as const;
const TP3 = [60.83, 11.398] as const;
const FP = [60.7985, 11.51] as const;

const modal = () => page.locator("#app-portal-root");
const section = (heading: string) =>
  modal().locator("div.rounded-lg", { has: page.locator("span.font-semibold", { hasText: new RegExp(`^${heading}$`) }) }).first();
const loadContest = async (contestId: number) => {
  await page.goto(`/mission-dashboard/${contestId}`);
  await page.getByText("Registered teams").waitFor();
  await page.waitForTimeout(1500);
};

const form = () => page.locator("form.space-y-4");
const field = (label: string) => form().locator("div.form-control", { has: page.getByText(label, { exact: true }) }).first();
const fieldRow = (label: string) => form().locator("div.grid", { has: page.getByText(label, { exact: true }) }).first();
const bar = (name: string) => page.locator(".vis-item", { hasText: name }).first();
// The scheduling page opens with a long help panel on a first visit; folding it up leaves the form and the timeline in one picture
// The page remembers whether the panel was folded, so ask its button, not whether its text is in the page
const foldHelp = async () => {
  if (await page.getByRole("button", { name: "Hide the instructions" }).isVisible()) {
    await page.locator("h3", { hasText: "Scheduling flights" }).click();
    await page.waitForTimeout(600);
  }
};
const openScheduling = async () => {
  await page.getByRole("heading", { name: "Configuration", exact: true }).waitFor();
  await page.locator(".vis-timeline").waitFor();
  await page.waitForTimeout(2500);
  await foldHelp();
};
const confirmDialog = () => page.locator('[data-testid="schedule-confirm"]');
const runButton = () => page.getByRole("button", { name: "Run Scheduler" });
// Presses Run Scheduler and waits for what the site does with it: a run that only makes new flights is made at once, a run that moves or
// deletes flights opens the list of what it will do (answer it with confirmRun), a refusal shows its reason
const runScheduler = async () => {
  const answered = page.waitForResponse((response) => response.url().includes("schedule_contestants"));
  await runButton().click();
  await answered;
  await page.waitForTimeout(1200);
  if (await confirmDialog().isVisible()) return;
  await page.waitForFunction(() => !document.querySelector("form.space-y-4 button[type=submit] .loading"), undefined, { timeout: 90000 });
  await page.waitForTimeout(1500);
};
// Confirms the list and waits for the run
const confirmRun = async () => {
  const answered = page.waitForResponse((response) => response.url().includes("schedule_contestants"));
  await confirmDialog().getByRole("button", { name: "Schedule", exact: true }).click();
  await answered;
  await confirmDialog().waitFor({ state: "hidden" });
  await page.waitForTimeout(1500);
};
// Presses Run Scheduler and confirms when the site asks
const runAndConfirm = async () => {
  await runScheduler();
  if (await confirmDialog().isVisible()) await confirmRun();
};
const toTop = () => page.evaluate(() => window.scrollTo(0, 0));
const lockButton = () => page.getByRole("button", { name: /^(Lock|Unlock)$/ });
const undoToast = () => page.locator('[data-testid="undo-toast"]');
const dismissUndo = async () => {
  if (await undoToast().isVisible()) await undoToast().getByRole("button", { name: "Dismiss" }).click();
};
// The row of one aeroplane on the timeline, found by the order of the labels on the left
const aircraftRow = async (registration: string) => {
  const labels = await page.locator(".vis-labelset .vis-label").allTextContents();
  const index = labels.findIndex((text) => text.includes(registration));
  if (index < 0) throw new Error(`No row for ${registration} on the timeline`);
  return page.locator(".vis-foreground .vis-group").nth(index);
};
// Moves a selected bar sideways with the mouse: the bar of the timeline must be selected (clicked) first
const dragBar = async (name: string, dx: number) => {
  const box = (await bar(name).boundingBox())!;
  const y = box.y + box.height / 2;
  await page.mouse.move(box.x + box.width / 2, y);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width / 2 + dx, y, { steps: 14 });
  await page.mouse.up();
  // Out of the way of the bar: its tooltip would still show the take-off from before the move
  const away = (await page.getByRole("heading", { name: "Timeline", exact: true }).boundingBox())!;
  await page.mouse.move(away.x + away.width + 200, away.y);
  await page.waitForTimeout(1500);
};
// The sideways distance that puts the left edge (the take-off) of one bar at the left edge of another plus [extra] pixels
const alignDx = async (name: string, other: string, extra: number) =>
  (await bar(other).boundingBox())!.x - (await bar(name).boundingBox())!.x + extra;

export default defineTutorial({
  title: "Scheduling the start list",
  subtitle: "How every team gets a take-off time: what the scheduling tool needs, what it guarantees, how to move and lock a flight, what a run asks you to confirm, and what to do when it will not fit.",
  series: "For organisers",
  next: "Changing many contestants at once",
  description: [
    "Scheduling is how the teams of a contest get their take-off times on a task. The scheduling tool takes the teams you choose, the length of each flight and a handful of " +
      "rules, and finds start times for all of them at once: no two take-offs too close together, nobody overtaking another aircraft on the route, and an aeroplane, a crew " +
      "member or a tracker used twice given time between its flights. Each flight is a contestant of the task.",
    "This video is for an organiser who has registered the teams and made the task. It opens the tool from the contest page, goes through the settings, runs it for eleven teams " +
      "of which two share an aeroplane, and reads the timeline and the timetable. It then moves one flight by hand, locks it and runs the tool again, confirming the list of " +
      "flights that get a new time. It shows what happens when locked flights cannot all be true, adds one late pilot with Quick Add, and ends with the start list for print.",
    "The tool only plans times: nothing is flown in this video. Changing many flights at once, and the flight orders the pilots receive, have their own videos.",
  ],
  learn: [
    "Open the scheduling tool and choose which teams to schedule",
    "Set the first take-off and the minimum gaps between take-offs and landings",
    "Set the time an aeroplane, a crew member or a tracker needs between two flights",
    "Run the scheduler and read the timeline and the timetable",
    "Move a flight by hand, undo a move, lock a flight, and run the scheduler again around it",
    "Check what a run will change before you confirm it",
    "Read a refusal and get out of it",
    "Add a late pilot with Quick Add",
    "Print the start list or download it as a file",
  ],
  links: [
    { label: "Create a contest", url: "/display/contest/create/" },
    { label: "Your contests", url: "/?tab=editorContests" },
    { label: "Contest Manager Guide", url: "airsports.no/docs/03_Contest_Manager_Guide" },
    { label: "Your first contest in 15 minutes", url: "airsports.no/docs/12_First_Contest_in_15_Minutes" },
    { label: "How ASLT works", url: "airsports.no/docs/00_How_ASLT_Works" },
    { label: "Tracking devices", url: "airsports.no/docs/06_Tracking_Devices" },
  ],
  cleanUp: {
    routes: [ROUTE],
    contests: [CONTEST],
  },
  startUrl: "/display/contest/create/",
  async run() {
    // Tomorrow, so that every time on screen is ahead of the clock whatever the hour: nothing is flown in this video
    const START = `${day(1)}T07:00`;
    const FINISH = `${day(1)}T18:00`;
    const FIRST_TAKEOFF = `${day(1)}T09:00`;
    // ── Hidden: what earlier runs left, the route, the contest, the task, the ten teams and the one that shares an aeroplane ──
    await startHidden();
    await backend("tutorial_remove_people", ["--aeroplane", SHARED_AIRCRAFT, "--club", NEW_CLUB]);
    await page.goto("/routeeditor/");
    await page.getByText("Create new route").click();
    await page.getByRole("button", { name: /^Precision/ }).click();
    await map.view(...VIEW);
    for (const point of [SP, TP1, TP2, TP3, FP]) await map.click(point[0], point[1]);
    await page.getByRole("textbox", { name: "Route Name" }).fill(ROUTE);
    await page.getByRole("button", { name: "Save Route" }).click();
    await page.waitForURL(/\/routeeditor\/edit\/\d+/);
    await page.waitForTimeout(1500);
    await page.goto("/display/contest/create/");
    await page.getByRole("heading", { name: "Create new Contest" }).waitFor();
    await page.getByRole("textbox", { name: "Name" }).fill(CONTEST);
    await page.locator("#id_start_time").fill(START);
    await page.locator("#id_finish_time").fill(FINISH);
    await page.locator("#submit-id-submit").click();
    await page.waitForURL(/\/mission-dashboard\/\d+/);
    const contestId = Number(page.url().match(/mission-dashboard\/(\d+)/)![1]);
    await page.getByText(CONTEST, { exact: true }).first().waitFor();
    await page.getByRole("button", { name: "Add navigation task" }).first().click();
    await page.getByRole("combobox", { name: "Task type Choose a task type" }).click();
    await page.locator(".my-react-select__option").getByText("Precision", { exact: true }).click();
    await page.getByRole("combobox", { name: /Route/ }).focus();
    await page.keyboard.insertText(ROUTE);
    await page.locator(".my-react-select__option").getByText(ROUTE, { exact: true }).click();
    await page.getByRole("textbox", { name: "Name" }).fill(TASK);
    await page.getByRole("textbox", { name: "Start time" }).fill(START);
    await page.getByRole("textbox", { name: "Finish time" }).fill(FINISH);
    await page.getByRole("button", { name: "Create navigation task" }).click();
    await page.getByRole("link", { name: TASK, exact: true }).waitFor();
    await loadContest(contestId);
    // The ten teams of an earlier contest
    await page.getByRole("button", { name: "Copy from a contest" }).click();
    await page.getByText("Source contest", { exact: true }).waitFor({ timeout: 90000 });
    await modal().getByRole("combobox").focus();
    await page.keyboard.insertText(SOURCE_CONTEST);
    await page.locator(".my-react-select__option", { hasText: SOURCE_CONTEST }).first().click();
    await modal().getByRole("button", { name: "Import teams" }).click();
    await modal().getByText(/teams imported/).waitFor({ timeout: 60000 });
    await modal().getByRole("button", { name: "Close" }).click();
    await page.getByText("Import teams from another contest").waitFor({ state: "hidden" });
    await page.locator("li", { hasText: "Wanda Windsock" }).first().waitFor();
    // One more team by hand: an existing pilot in an existing aeroplane (nothing new is made in the people or aircraft lists, only a club)
    await page.getByRole("button", { name: "Add team" }).first().click();
    await page.getByRole("heading", { name: "Register a team" }).waitFor();
    await section("Pilot").getByRole("tab", { name: "Existing" }).click();
    await section("Pilot").getByRole("combobox").focus();
    await page.keyboard.insertText(SHARING_PILOT);
    await page.locator(".my-react-select__option", { hasText: SHARING_PILOT }).first().click();
    await section("Aeroplane").getByRole("combobox").focus();
    await page.keyboard.insertText(SHARED_AIRCRAFT);
    await page.keyboard.press("Enter");
    await section("Club").getByRole("combobox").first().focus();
    await page.keyboard.insertText(NEW_CLUB);
    await page.keyboard.press("Enter");
    await modal().getByRole("button", { name: "Register team" }).click();
    await page.getByRole("heading", { name: "Register a team" }).waitFor({ state: "hidden" });
    await page.locator("li", { hasText: SHARING_PILOT }).first().waitFor();
    await loadContest(contestId);
    await endHidden();

    // ── Introduction: the contest page and the way to the tool ──
    await say("Eleven teams, one task and one runway: who takes off when? The scheduling tool works it out, and you can still move anyone.", { aside: true });
    await narrate("The set-up list on the contest page has a step called {Schedule start times}.", async () => {
      await highlight(page.getByText("Schedule start times").locator("xpath=../.."), { durationMs: 3500 });
    });
    await narrate("{Open scheduling} takes you to the tool. The task page has the same tool under Scheduling.", async () => {
      await highlight(page.getByRole("link", { name: "Open scheduling" }), { durationMs: 3000 });
    });
    // Hidden: the page loads its teams and the task before it can be seen
    await startHidden();
    await page.getByRole("link", { name: "Open scheduling" }).click();
    await openScheduling();
    await endHidden();

    // ── Phase: What the tool needs ──
    await chapter("What the tool needs");
    await narrate("Every team of the contest is listed. {Select All} ticks them.", async () => {
      await page.getByText("Select All", { exact: true }).click();
    });
    await narrate("{Gus Gyroscope} is a late entry, so {leave him out} for now.", async () => {
      await highlight(form().locator("label", { hasText: LATE_ENTRY }), { durationMs: 2500 });
      await form().locator("label", { hasText: LATE_ENTRY }).getByRole("checkbox").uncheck();
    });
    await narrate("{Tilda Tailwheel and Wanda Windsock} fly the same aircraft. The tool has to keep them apart.", async () => {
      await form().locator("div.h-64").evaluate((element) => element.scrollTo(0, 1000));
      await highlight(form().locator("div.h-64"), { durationMs: 4500 });
    });
    await narrate("{Reschedule From} says which flights the tool may move. {Takeoff Time} is the first take-off. It starts at the time now, so type your own.", async () => {
      await form().locator('input[type="datetime-local"]').nth(0).fill(FIRST_TAKEOFF);
      await form().locator('input[type="datetime-local"]').nth(1).fill(FIRST_TAKEOFF);
    });
    await narrate("{Start Interval} is the shortest time between two take-offs. Finish Interval is the shortest between two landings.", async () => {
      await highlight(fieldRow("Start Interval (min)"), { durationMs: 4500 });
    });
    await say("Together they stop anybody overtaking on the route. A fast aircraft behind a slow one would catch it, so the tool spaces them until the landing order follows the take-off order.", { aside: true });
    await narrate("{Aircraft Switch} is the time an aircraft needs between two crews. Tracker Switch is the same for a hardware tracker.", async () => {
      await highlight(fieldRow("Aircraft Switch (min)"), { durationMs: 4500 });
    });
    await narrate("{Crew Switch} is the time a person needs to change crew. Tracker Lead Time is how long before take-off tracking starts.", async () => {
      await highlight(fieldRow("Crew Switch (min)"), { durationMs: 4500 });
    });
    await say("How long each flight lasts comes from the route, the wind and the team's airspeed. The values here are sensible for a first run.", { aside: true });

    // ── Phase: Run it ──
    await chapter("Run it");
    await narrate("Press {Run Scheduler}.", async () => {
      await highlight(page.getByRole("button", { name: "Run Scheduler" }), { durationMs: 1500 });
      await runScheduler();
    });
    await narrate("Each row of the timeline is {an aircraft}, and each bar is one flight, numbered in take-off order.", async () => {
      await highlight(page.locator(".vis-timeline"), { durationMs: 4500 });
    });
    await narrate("{The shared aircraft} has two flights on its row, with the switch time between them.", async () => {
      await highlight(await aircraftRow(SHARED_AIRCRAFT), { durationMs: 4500 });
    });
    await narrate("{The timetable} gives the planning, take-off, start point and landing time of every team.", async () => {
      await highlight(page.locator("table").filter({ hasText: "Airspeed" }).first(), { durationMs: 5000 });
    });
    await say("Landing times only rise down the list. All times are in the contest's time zone, which is named above the timetable.", { aside: true });
    await toTop();

    // ── Phase: Move one flight and lock it ──
    await chapter("Move one flight and lock it");
    await narrate("Stella Stall has asked for an early slot. {Click her bar} to select it.", async () => {
      await bar(MOVED).click();
    });
    await narrate("Then {drag it} earlier.", async () => {
      await dragBar(MOVED, await alignDx(MOVED, "Tailwheel", 26));
    });
    await narrate("The flight lands on a whole minute, and {a message} offers Undo for a few seconds.", async () => {
      await highlight(undoToast(), { durationMs: 3500 });
    });
    // The message with Undo is closed as the line ends, so it does not cover the picture of the Lock line
    await narrate("The tool never blocks a move. It warns about what the move breaks, here a flight that would now be overtaken.", async () => {
      await dismissUndo();
    }, { anchor: "end" });
    await narrate("Press {Lock}. The padlock means a run will not move her.", async () => {
      await lockButton().click();
      await page.waitForTimeout(1200);
    });
    await narrate("Now {run it again}.", async () => {
      await runScheduler();
    });
    await narrate("Before anything changes, {the tool lists} every flight that gets a new take-off time.", async () => {
      await highlight(confirmDialog().locator(".modal-box"), { durationMs: 4500 });
    });
    await say("A run that would delete a flight says so here in red. Nothing has happened until you confirm.", { aside: true });
    await narrate("Press {Schedule}.", async () => {
      await confirmRun();
    });
    await say("Everyone else is placed around her, in the same order as before. A flight keeps its number through every run.", { aside: true });
    await say("A flight that has started is never moved, and a flight a pilot booked is kept unless you tick the box for it.", { aside: true });

    // ── Phase: When it does not fit ──
    await chapter("When it does not fit");
    await say("The tool can fail only when the flights you have locked cannot all be true together.", { aside: true });
    await narrate("{Select} the flight of Nils Navigator.", async () => {
      await bar(SECOND_MOVED).click();
    });
    await narrate("{Drag} it to two minutes after Stella.", async () => {
      await dragBar(SECOND_MOVED, await alignDx(SECOND_MOVED, MOVED, 8));
    });
    await narrate("{Lock} it too.", async () => {
      await dismissUndo();
      await lockButton().click();
      await page.waitForTimeout(1000);
    });
    await narrate("Press {Run Scheduler}.", async () => {
      await runScheduler();
    });
    await narrate("It refuses, and {the message} names the two locked flights that are closer than the start interval.", async () => {
      await highlight(form().locator("xpath=..").locator(".alert-error").first(), { durationMs: 5000 });
    });
    await narrate("{Unlock} Nils, and run again.", async () => {
      await bar(SECOND_MOVED).click();
      await lockButton().click();
      await page.waitForTimeout(1000);
    });
    await startHidden();
    await runAndConfirm();
    await toTop();
    await endHidden();
    await say("Now everything fits again.", { aside: true });

    // ── Phase: A late entry ──
    await chapter("A late entry");
    // Hidden: the task page
    await startHidden();
    await page.getByRole("link", { name: "Back to navigation task" }).click();
    await page.getByText("Contestants (10)").waitFor();
    await page.waitForTimeout(800);
    await endHidden();
    await narrate("Gus Gyroscope came late. {Quick Add} adds one team to the task, with a start time you choose.", async () => {
      await page.getByRole("button", { name: "Quick Add" }).click();
      await page.getByLabel("Team").waitFor();
    });
    await narrate("Choose {his team}, and give a time after the others.", async () => {
      await page.getByLabel("Team").locator("option", { hasText: LATE_ENTRY }).waitFor({ state: "attached" });
      const teams = await page.getByLabel("Team").locator("option").allTextContents();
      const value = await page.getByLabel("Team").locator("option").nth(teams.findIndex((text) => text.includes(LATE_ENTRY))).getAttribute("value");
      await page.getByLabel("Team").selectOption({ value: value! });
      await page.getByLabel("Time at starting point").fill(`${day(1)}T11:00`);
    });
    await narrate("Press {Create}.", async () => {
      await page.getByRole("button", { name: "Create", exact: true }).click();
      await page.getByText("Contestants (11)").waitFor();
    });
    // Hidden: back to the tool
    await startHidden();
    await page.getByRole("link", { name: /Scheduling/ }).click();
    await openScheduling();
    await endHidden();
    await narrate("{He is on the timeline} at the time you gave him, with a padlock: a later run will not move him.", async () => {
      await highlight(page.locator(".vis-item", { hasText: "Gyroscope" }).first(), { durationMs: 3500 });
    });
    await say("A run does not stop at the task's finish time, but it warns you when a flight would land after it.", { aside: true });

    // ── Phase: The start list on paper ──
    await chapter("The start list on paper");
    await narrate("{Print start list} prints the timetable, with the contest, the task, the date and the time zone at the top.", async () => {
      await highlight(page.getByRole("button", { name: "Print start list" }), { durationMs: 4000 });
    });
    await narrate("{Download CSV} gives the same list as a file for a spreadsheet, with navigator, aircraft and tracker.", async () => {
      await highlight(page.getByRole("button", { name: "Download CSV" }), { durationMs: 4000 });
    });
    await say("The start list is set. Changing many contestants at once is the next video, and the flight orders the pilots receive come after it.", { aside: true });
  },
});

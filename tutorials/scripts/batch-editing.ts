import { defineTutorial } from "../src/runner/tutorial";

// Everything the video creates has a fictional name only this tutorial uses, and is in cleanUp
const CONTEST = "Fernhill Weather Cup";
const ROUTE = "Fernhill Batch Zigzag";
const TASK = "Weekend precision";
// The seeded fictional contest with ten teams, found by typing its whole name
const SOURCE_CONTEST = "Starmoen Open";
// The team that flew this morning: added with Quick Add earlier today and given a generated, scored flight
const FLOWN = "Skipper Slipstream";
// The flight whose airspeed the video changes by hand
const EDITED = "Wanda Windsock";
const NEW_AIRSPEED = "95";
// The flight that flew must be over when it is generated: before 09:00 the video uses yesterday for it (the site accepts it)
const DAY = new Date().getHours() < 9 ? -1 : 0;

// The route of the other first-task videos: it saves with no warning
const VIEW = [60.8, 11.315, 12] as const;
const SP = [60.765, 11.12] as const;
const TP1 = [60.813, 11.203] as const;
const TP2 = [60.7815, 11.315] as const;
const TP3 = [60.83, 11.398] as const;
const FP = [60.7985, 11.51] as const;

const modal = () => page.locator("#app-portal-root");
const schedulingForm = () => page.locator("form.space-y-4");
// The batch update window, a native dialog of the task page
const batch = () => page.locator("dialog", { has: page.getByRole("heading", { name: "Batch update contestants" }) });
const editDialog = () => page.locator("dialog", { has: page.getByRole("heading", { name: "Edit contestant" }) });
const row = (name: string) => page.locator("tbody tr", { hasText: name }).first();
// Columns of the contestants table: #, Team, Live, Tracking, Timing, AS, Wind, State, Actions
const cell = (name: string, column: number) => row(name).locator("td").nth(column);
const contestantsTable = () => page.locator("table", { has: page.getByRole("columnheader", { name: "Wind" }) }).first();
const openManage = () => page.getByText("Manage", { exact: true }).click();
const loadTask = async (contestId: number, taskId: number, count: number) => {
  await page.goto(`/mission-dashboard/${contestId}/task/${taskId}`);
  await page.getByText(`Contestants (${count})`).waitFor();
  await page.waitForTimeout(1500);
};
// Presses the window's Update button and waits for the answer of the site
const pressUpdate = async () => {
  const answered = page.waitForResponse((response) => response.url().includes("batch_update_contestants"));
  await batch().getByRole("button", { name: /^Update \d+ contestant/ }).click();
  await answered;
  await batch().getByText(/^Updated \d+ of \d+/).waitFor();
  await page.waitForTimeout(1200);
};
const closeBatch = async () => {
  await batch().getByRole("button", { name: "✕" }).click();
  await batch().waitFor({ state: "hidden" });
  await page.waitForTimeout(800);
};

export default defineTutorial({
  title: "Changing many contestants at once",
  subtitle: "When the weather changes the plan: a new wind for every flight, the whole field moved later, one flight's airspeed, and clearing the task's flights.",
  series: "For organisers",
  next: "Flight orders",
  description: [
    "Each flight on a navigation task is a contestant: a team with its own take-off time, airspeed and wind. When the forecast changes or fog holds everybody on the ground, " +
      "you do not have to open every flight. Batch update gives the flights you choose a new wind, works out their finish times again, and can shift all their times by the " +
      "same number of minutes. A flight that has already started, or has a track or a score, is left as it is and named.",
    "This video is for an organiser with a scheduled start list. It gives the whole field a new wind, then moves the field 45 minutes later for a weather delay, keeping " +
      "the order and the gaps. It changes one pilot's airspeed in the flight's own form, which batch update does not do, and ends by clearing all the flights of the task.",
    "The change is made for all the chosen flights or for none, so a wind that one aircraft cannot fly in never leaves half the field changed.",
  ],
  learn: [
    "Open batch update and choose the flights it changes",
    "Give many flights a new wind and see their finish times worked out again",
    "Move the whole field later or earlier and keep the gaps between take-offs",
    "Understand which flights are skipped, and why",
    "Change one flight's airspeed in its own form",
    "Clear all the flights of a task, and know what that removes",
  ],
  links: [
    { label: "Your contests", url: "/?tab=editorContests" },
    { label: "Contest Manager Guide", url: "airsports.no/docs/03_Contest_Manager_Guide" },
    { label: "WPFC Contest Manager Guide", url: "airsports.no/docs/10_WPFC_Contest_Manager_Guide" },
    { label: "How ASLT works", url: "airsports.no/docs/00_How_ASLT_Works" },
  ],
  cleanUp: {
    routes: [ROUTE],
    contests: [CONTEST],
  },
  startUrl: "/display/contest/create/",
  async run() {
    // The contest and the task run from early on the flown flight's day to tomorrow evening: one flight flown this morning, the field tomorrow
    const START = `${day(DAY)}T06:00`;
    const FINISH = `${day(1)}T18:00`;
    const FLOWN_START_POINT = `${day(DAY)}T07:00`;
    const FIRST_TAKEOFF = `${day(1)}T09:00`;
    // ── Hidden: the route, the contest, the task, ten teams, the flown flight and the scheduled field ──
    await startHidden();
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
    const taskHref = await page.getByRole("link", { name: TASK, exact: true }).getAttribute("href");
    const taskId = Number(taskHref!.match(/task\/(\d+)/)![1]);
    // The ten teams of the seeded contest
    await page.goto(`/mission-dashboard/${contestId}`);
    await page.getByText("Registered teams").waitFor();
    await page.waitForTimeout(1500);
    await page.getByRole("button", { name: "Copy from a contest" }).click();
    await page.getByText("Source contest", { exact: true }).waitFor({ timeout: 90000 });
    await modal().getByRole("combobox").focus();
    await page.keyboard.insertText(SOURCE_CONTEST);
    await page.locator(".my-react-select__option", { hasText: SOURCE_CONTEST }).first().click();
    await modal().getByRole("button", { name: "Import teams" }).click();
    await modal().getByText(/teams imported/).waitFor({ timeout: 60000 });
    await modal().getByRole("button", { name: "Close" }).click();
    // One team flew this morning: Quick Add, then a generated, scored flight at its own times
    await loadTask(contestId, taskId, 0);
    await page.getByRole("button", { name: "Quick Add" }).click();
    await page.getByLabel("Team").locator("option", { hasText: FLOWN }).waitFor({ state: "attached" });
    const teams = await page.getByLabel("Team").locator("option").allTextContents();
    const flownTeam = await page.getByLabel("Team").locator("option").nth(teams.findIndex((text) => text.includes(FLOWN))).getAttribute("value");
    await page.getByLabel("Team").selectOption({ value: flownTeam! });
    await page.getByLabel("Time at starting point").fill(FLOWN_START_POINT);
    await page.getByRole("button", { name: "Create", exact: true }).click();
    await page.getByText("Contestants (1)").waitFor();
    const entries: { id: number }[] = await (await page.request.get(`/api/v1/contests/${contestId}/navigationtasks/${taskId}/contestants/`)).json();
    await backend("tutorial_flights", [
      "--owner", account.email, "--task", TASK, "--contest", CONTEST, "--contestant", String(entries[0].id), "--recipe", "typical", "--json",
    ]);
    // The other nine teams get their start times tomorrow from the scheduling tool
    await page.getByRole("link", { name: /Scheduling/ }).click();
    await page.getByRole("heading", { name: "Configuration", exact: true }).waitFor();
    await page.locator(".vis-timeline").waitFor();
    await page.waitForTimeout(2500);
    await page.getByText("Select All", { exact: true }).click();
    await schedulingForm().locator("label", { hasText: FLOWN }).getByRole("checkbox").uncheck();
    await schedulingForm().locator('input[type="datetime-local"]').nth(0).fill(FIRST_TAKEOFF);
    await schedulingForm().locator('input[type="datetime-local"]').nth(1).fill(FIRST_TAKEOFF);
    const scheduled = page.waitForResponse((response) => response.url().includes("schedule_contestants"));
    await page.getByRole("button", { name: "Run Scheduler" }).click();
    await scheduled;
    await page.waitForTimeout(1500);
    const confirm = page.locator('[data-testid="schedule-confirm"]');
    if (await confirm.isVisible()) {
      const confirmed = page.waitForResponse((response) => response.url().includes("schedule_contestants"));
      await confirm.getByRole("button", { name: "Schedule", exact: true }).click();
      await confirmed;
    }
    await page.waitForFunction(() => !document.querySelector("form.space-y-4 button[type=submit] .loading"), undefined, { timeout: 90000 });
    await loadTask(contestId, taskId, 10);
    await endHidden();

    // ── Introduction: the task's start list ──
    await say("The start list is made, and the forecast changes. You can change many flights in one go instead of opening each one.", { aside: true });
    await narrate("{This task} has ten flights. One pilot flew this morning, and nine take off tomorrow.", async () => {
      await highlight(contestantsTable(), { durationMs: 4500 });
    });

    // ── Phase: A new wind for every flight ──
    await chapter("A new wind for every flight");
    await narrate("Open {Manage}.", async () => {
      await openManage();
    });
    await narrate("Choose {Batch update contestants}.", async () => {
      await page.getByRole("button", { name: "Batch update contestants" }).click();
      await batch().getByRole("heading", { name: "Batch update contestants" }).waitFor();
    });
    await narrate("{Select all} ticks every flight of the task.", async () => {
      await batch().getByLabel("Select all").check();
    });
    await narrate("Tick {Update wind speed and direction}.", async () => {
      await batch().getByLabel("Update wind speed/direction").check();
    });
    await narrate("The new forecast is {twelve knots},", async () => {
      await batch().getByLabel("Wind speed (knots)").fill("12");
    });
    await narrate("from {two hundred and forty degrees}.", async () => {
      await batch().getByLabel("Wind direction (0-360°, from)").fill("240");
    });
    await narrate("Press {Update}.", async () => {
      await pressUpdate();
    });
    await narrate("{Nine of the ten flights} are changed.", async () => {
      await highlight(batch().getByText(/^Updated \d+ of \d+/), { durationMs: 2500 });
    });
    await narrate("{The flight that has already flown} is skipped, and the window says why.", async () => {
      await highlight(batch().locator('[data-testid="batch-skipped"]'), { durationMs: 3500 });
    });
    await narrate("{Close} the window.", async () => {
      await closeBatch();
    });
    await narrate("{The wind column} now reads two forty over twelve, and each finish time is worked out again for the new wind.", async () => {
      await highlight(cell(EDITED, 6), { durationMs: 2500 });
    });
    await say("A changed flight loses the flight order made before the change. Generate the flight orders again, and tell your pilots.", { aside: true });

    // ── Phase: Moving the whole field ──
    await chapter("Moving the whole field");
    await say("Now fog holds everybody on the ground for three quarters of an hour.", { aside: true });
    await narrate("Open {the same window} again.", async () => {
      await openManage();
      await page.getByRole("button", { name: "Batch update contestants" }).click();
      await batch().getByRole("heading", { name: "Batch update contestants" }).waitFor();
    });
    // The window keeps its ticks and the last result when it is opened again (a finding): say so, as it is on screen
    await narrate("It keeps {your ticks and the last result} until you press Update again.", async () => {
      await highlight(batch().getByText(/^Updated \d+ of \d+/), { durationMs: 2500 });
    });
    await narrate("This time {leave the wind} as it is.", async () => {
      await batch().getByLabel("Update wind speed/direction").uncheck();
    });
    await narrate("Tick {Shift contestant times}.", async () => {
      await batch().getByLabel("Shift contestant times").check();
    });
    await narrate("Type {forty-five} minutes. A negative number moves the flights earlier.", async () => {
      await batch().getByLabel("Time shift (minutes, negative = earlier)").fill("45");
    });
    await narrate("Press {Update}.", async () => {
      await pressUpdate();
    });
    await narrate("{Close} the window.", async () => {
      await closeBatch();
    });
    await narrate("{Every time} of a flight moves by the same amount: tracking start, take-off and finish.", async () => {
      await highlight(cell(EDITED, 4), { durationMs: 3500 });
    });
    await say("The order and the gaps between take-offs stay exactly as the scheduler made them. If one flight cannot take a change, nothing is changed at all.", { aside: true });

    // ── Phase: One flight's airspeed ──
    await chapter("One flight's airspeed");
    await say("Batch update changes the wind and the times, not the airspeed. Airspeed belongs to each flight.", { aside: true });
    await narrate("Click {the pilot's name} to open her flight.", async () => {
      await row(EDITED).getByRole("button", { name: new RegExp(EDITED) }).click();
      await editDialog().getByRole("heading", { name: "Edit contestant" }).waitFor();
      await editDialog().getByLabel("Air speed").waitFor();
      await page.waitForTimeout(800);
    });
    await narrate("Type {the new air speed}.", async () => {
      await editDialog().getByLabel("Air speed").fill(NEW_AIRSPEED);
    });
    await narrate("Press {Save}.", async () => {
      await editDialog().getByRole("button", { name: "Save", exact: true }).click();
      await editDialog().waitFor({ state: "hidden" });
      await page.waitForTimeout(1200);
    });
    await narrate("{Her airspeed} is changed on this flight only. The team's own value is a default for flights added later.", async () => {
      await highlight(cell(EDITED, 5), { durationMs: 3000 });
    });
    // The form does not work out the finish again for the new speed (a finding): say so honestly
    await narrate("{The finish time} is not worked out again here, so check it when a flight becomes slower.", async () => {
      await highlight(cell(EDITED, 4), { durationMs: 3000 });
    });

    // ── Phase: Clearing contestants ──
    await chapter("Clearing contestants");
    await say("Sometimes it is quicker to start the start list again.", { aside: true });
    await narrate("Open {Manage}.", async () => {
      await openManage();
    });
    await narrate("{Clear contestants} removes every flight of the task.", async () => {
      await highlight(page.getByRole("button", { name: "Clear contestants" }), { durationMs: 2500 });
    });
    // The browser's own confirmation is not drawn in the recording: the card shows its question
    await narrate("{The site asks once}, then removes them all, also flights that have flown, with their tracks and scores.", async () => {
      await overlay("Remove all contestants from this navigation task?", { title: "The site asks", position: "center", durationMs: 3000, wait: true });
      await page.getByRole("button", { name: "Clear contestants" }).click();
      await page.getByText("Contestants (0)").waitFor();
      await page.waitForTimeout(1000);
    });
    await narrate("{The task is empty.} The teams stay registered in the contest.", async () => {
      await highlight(page.getByText("No contestants yet").locator("xpath=.."), { durationMs: 3500 });
    });
    await say("Run the scheduler again to give them new times. The flight orders the pilots receive are the next video.", { aside: true });
  },
});

import { defineTutorial } from "../src/runner/tutorial";

// Everything the video creates has a fictional name only this tutorial uses, and is in cleanUp
const CONTEST = "Hollowmere Rules Cup";
const ROUTE = "Hollowmere Scorecard Zigzag";
const TASK = "Saturday precision";
// tutorial_flights' second pilot, who flies 14 s late at WP 2 (the first, Ace Demo, flies a perfect flight)
const LATE = "Chuck the Pilot";
// The turning points' penalty per second: 3 in FAI Precision 2020, 1 after the change
const NEW_PENALTY = "1";

// The zigzag of the other organiser videos: it saves with no warning, and every turn is under 90 degrees (no procedure turns)
const VIEW = [60.8, 11.315, 12] as const;
const SP = [60.765, 11.12] as const;
const TP1 = [60.813, 11.203] as const;
const TP2 = [60.7815, 11.315] as const;
const TP3 = [60.83, 11.398] as const;
const FP = [60.7985, 11.51] as const;

const row = (name: string) => page.locator("tbody tr", { hasText: name }).first();
const contestantsTable = () => page.locator("table", { has: page.getByRole("columnheader", { name: "Wind" }) }).first();
const penaltiesDialog = () => page.locator("dialog[open]", { has: page.getByText(/^Gate times & penalties/) });
const gateRow = (gate: string) => penaltiesDialog().locator("tr", { has: page.locator("td", { hasText: new RegExp(`^${gate}$`) }) });
const recalculateDialog = () => page.locator("dialog[open]", { has: page.getByRole("heading", { name: "Recalculate with new start time" }) });
// A card of the scorecard page, found by its heading (which gets a dot when a value in it differs from standard)
const card = (title: string) => page.locator(".card").filter({ has: page.locator("h3", { hasText: new RegExp(`^${title}`) }) });
// The box of one field of the scorecard page: its label, its reset arrow and its input
const field = (id: string) => page.locator(`#${id}`).locator("xpath=..");
const scorecardSelect = () => page.locator("label.form-control", { hasText: "Scorecard" }).locator(".my-react-select__control");
const openPenalties = async (name: string) => {
  await row(name).getByText("Actions").click();
  await page.waitForTimeout(400);
  await page.getByRole("button", { name: "View / remove penalties" }).click();
  await gateRow("WP 2").waitFor();
  await page.waitForTimeout(1200);
};
const closePenalties = async () => {
  await penaltiesDialog().getByRole("button", { name: "✕" }).click();
  await penaltiesDialog().waitFor({ state: "hidden" });
  // The Actions menu opens again under the mouse after the dialog closes
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
  await page.mouse.move(1750, 950);
  await page.waitForTimeout(600);
};

export default defineTutorial({
  title: "Scorecards",
  subtitle: "What a scorecard is, how to change its values for one task, and what a change does to the scores pilots already have.",
  series: "For organisers",
  next: "On the day and after",
  description: [
    "A scorecard holds the rules a navigation task is scored by: how many points a second early or late at a gate costs, the grace period " +
      "before those points start, what a missed gate, backtracking or a prohibited zone costs, and so on. Every task type has standard scorecards, " +
      "such as FAI Precision 2020, and each task gets its own copy of the one chosen when the task is made, so changing it never touches another task.",
    "This video is for organisers. It picks the scorecard when a precision task is made, opens the task's own copy, explains the page and its " +
      "\"How this task is scored\" box, and lowers the penalty per second at the turning points. Then it shows what that change does to a pilot who " +
      "has already flown: nothing, until the flight is recalculated, after which his score follows the new rule. It ends with putting the standard values back.",
    "A dot marks every value that differs from the standard scorecard, so you can always see what you changed and reset it.",
  ],
  learn: [
    "Choose the scorecard when you make a task, and know that the task gets its own copy",
    "Find your way around the scorecard page: the scoring rules, the gates and the advanced values",
    "Change a value for one task and see which values differ from standard",
    "Understand why a saved change does not alter scores already given",
    "Recalculate a flight so that its score follows the new values",
    "Reset a value, a gate or the whole scorecard to standard",
  ],
  links: [
    { label: "Your contests", url: "/?tab=editorContests" },
    { label: "Competition types and scorecards", url: "airsports.no/docs/07_Competition_Types_and_Scorecards" },
    { label: "Contest Manager Guide: recalculation", url: "airsports.no/docs/03_Contest_Manager_Guide" },
    { label: "CIMA Task Guide: tuning the scorecard", url: "airsports.no/docs/11_CIMA_Task_Guide" },
  ],
  cleanUp: {
    routes: [ROUTE],
    contests: [CONTEST],
  },
  startUrl: "/routeeditor/",
  async run() {
    // The task starts early today, so that the generated flights are over (before 08:00 the flights command uses yesterday by itself)
    const START = `${day(0)}T06:00`;
    const FINISH = `${day(0)}T22:00`;
    // ── Hidden: the route, the contest, and the task dialog up to its Details step ──
    await startHidden();
    await page.getByText("Create new route").click();
    await page.getByRole("button", { name: /^Precision/ }).click();
    await map.view(...VIEW);
    for (const point of [SP, TP1, TP2, TP3, FP]) await map.click(point[0], point[1]);
    await page.keyboard.press("Escape");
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
    await page.waitForTimeout(1000);
    await page.getByRole("button", { name: "Add navigation task" }).first().click();
    await page.getByRole("combobox", { name: "Task type Choose a task type" }).click();
    await page.locator(".my-react-select__option").getByText("Precision", { exact: true }).click();
    await page.getByRole("combobox", { name: /Route/ }).focus();
    await page.keyboard.insertText(ROUTE);
    await page.locator(".my-react-select__option").getByText(ROUTE, { exact: true }).click();
    await page.getByRole("textbox", { name: "Name" }).fill(TASK);
    await page.getByRole("textbox", { name: "Start time" }).fill(START);
    await page.getByRole("textbox", { name: "Finish time" }).fill(FINISH);
    await scorecardSelect().getByText("FAI Precision 2020").waitFor();
    await page.waitForTimeout(1000);
    await endHidden();

    // ── Introduction: the scorecard is chosen with the task ──
    await say("A scorecard holds the rules a task is scored by: what each mistake costs, and how much time a pilot is given.", { aside: true });
    await chapter("What a scorecard is");
    await narrate("When you make a task, {its scorecard} is chosen in the last step.", async () => {
      await highlight(scorecardSelect(), { durationMs: 3000 });
    });
    await narrate("Each task type has {standard scorecards}, made from the rules of the sport.", async () => {
      await scorecardSelect().click();
      await page.locator(".my-react-select__menu").waitFor();
      await page.waitForTimeout(1500);
    });
    await narrate("The default for precision is {FAI Precision 2020}.", async () => {
      await page.locator(".my-react-select__option").getByText("FAI Precision 2020", { exact: true }).click();
    });
    await say("The task gets its own copy of it. Changing that copy never touches another task, or the standard.", { aside: true });
    await narrate("{Create the task}.", async () => {
      await highlight(page.getByRole("button", { name: "Create navigation task" }), { durationMs: 1800 });
    });
    // ── Hidden: the task is made, and two pilots fly it ──
    await startHidden();
    await page.getByRole("button", { name: "Create navigation task" }).click();
    await page.getByRole("link", { name: TASK, exact: true }).waitFor();
    const taskHref = await page.getByRole("link", { name: TASK, exact: true }).getAttribute("href");
    const taskId = Number(taskHref!.match(/task\/(\d+)/)![1]);
    await backend(
      "tutorial_flights",
      ["--owner", account.email, "--task", TASK, "--contest", CONTEST, "--flights", "2", "--recipe", "paths", "--paths", "WP 2:14s", "--json"],
      { timeoutMs: 300000 },
    );
    await page.goto(`/mission-dashboard/${contestId}/task/${taskId}`);
    await page.getByText("Contestants (2)").waitFor();
    await page.waitForTimeout(1500);
    await endHidden();

    // ── Phase: a flight that is already scored ──
    await chapter("A flight already scored");
    await narrate("{Two pilots} have flown this task this morning, and their flights are scored.", async () => {
      await highlight(contestantsTable(), { durationMs: 3500 });
    });
    await narrate("Open the second pilot's {Actions}.", async () => {
      await row(LATE).getByText("Actions").click();
      await page.waitForTimeout(400);
    });
    await narrate("Choose {View / remove penalties}.", async () => {
      await page.getByRole("button", { name: "View / remove penalties" }).click();
      await gateRow("WP 2").waitFor();
      await page.waitForTimeout(1200);
    });
    await narrate("He crossed {WP 2} fourteen seconds late, and got thirty-six points.", async () => {
      await highlight(gateRow("WP 2"), { durationMs: 4000 });
    });
    await say("The first two seconds are free. Each of the twelve seconds after them costs three points.", { aside: true });
    await narrate("{Close} the window.", async () => {
      await closePenalties();
    });

    // ── Phase: the scorecard page ──
    await chapter("The task's scorecard");
    await narrate("The task's own copy is behind {Scorecard}.", async () => {
      await highlight(page.getByRole("link", { name: "Scorecard" }), { durationMs: 2000 });
    });
    await startHidden();
    await page.getByRole("link", { name: "Scorecard" }).click();
    await page.getByText("Scoring parameters").waitFor();
    await card("Turning Point").waitFor();
    await page.waitForTimeout(1500);
    await endHidden();
    await narrate("{How this task is scored} says in words how the scores of this task are made.", async () => {
      await highlight(page.getByTestId("scoring-explanation-preview"), { durationMs: 4000 });
    });
    await narrate("{The scoring rules} on the left cover the whole flight: backtracking, zones and observation photos.", async () => {
      await highlight(page.getByRole("heading", { name: "Scoring rules" }).locator("xpath=.."), { durationMs: 4000 });
    });
    await narrate("{The gates} on the right have the timing rules of each kind of gate.", async () => {
      await highlight(page.getByRole("heading", { name: "Gates" }).locator("xpath=.."), { durationMs: 3500 });
    });
    await say("Only what this task's route can use is listed. Each card shows its main values in one line.", { aside: true });
    await narrate("Open {Turning Point}.", async () => {
      await card("Turning Point").getByRole("button").first().click();
      await page.locator("#tp-penalty_per_second").waitFor();
      await page.waitForTimeout(600);
    });
    await narrate("{The grace periods} are the seconds that cost nothing: before the planned time, and {after} it.", async () => {
      await highlight(field("tp-graceperiod_before"), { durationMs: 2200 });
      await highlight(field("tp-graceperiod_after"), { durationMs: 2500 });
    });
    await narrate("{Penalty per second} is what each second beyond them costs, up to the maximum penalty.", async () => {
      await highlight(field("tp-penalty_per_second"), { durationMs: 3500 });
    });
    await narrate("Rarely used values are under {Advanced}.", async () => {
      await highlight(card("Turning Point").locator(".collapse"), { durationMs: 2500 });
    });

    // ── Phase: changing a value ──
    await chapter("Changing a value");
    await say("Say this is a training day, and late turning points should cost less.", { aside: true });
    await narrate("{Change the penalty per second} from three to one.", async () => {
      await page.locator("#tp-penalty_per_second").fill(NEW_PENALTY);
      await page.waitForTimeout(800);
    });
    await narrate("{A dot} now marks the value, and the card, as different from the standard scorecard.", async () => {
      await highlight(field("tp-penalty_per_second").locator("label"), { durationMs: 3500 });
    });
    await narrate("{The arrow} beside it puts back the standard value.", async () => {
      await highlight(field("tp-penalty_per_second").getByTitle("Reset to standard"), { durationMs: 2500 });
    });
    await narrate("Press {Save changes}.", async () => {
      await page.getByRole("button", { name: "Save changes" }).click();
      await page.getByText("Contestants (2)").waitFor();
      await page.waitForTimeout(1500);
    });

    // ── Phase: scores already given ──
    await chapter("Scores already given");
    await say("What happens to the pilot who has already flown? Look at his penalties again.", { aside: true });
    await startHidden();
    await openPenalties(LATE);
    await endHidden();
    await narrate("{WP 2} still costs him thirty-six points.", async () => {
      await highlight(gateRow("WP 2"), { durationMs: 3500 });
    });
    await say("A flight is scored while it is flown. A saved change counts for flights scored after it, not for those already done.", { aside: true });
    await closePenalties();
    await say("To score a flown flight with the new values, recalculate it.", { aside: true });
    await narrate("Open his {Actions} again.", async () => {
      await row(LATE).getByText("Actions").click();
      await page.waitForTimeout(400);
    });
    await narrate("{Recalculate live track} loads a tracked flight from the tracker again and scores it.", async () => {
      await highlight(page.getByRole("button", { name: "Recalculate live track" }), { durationMs: 3500 });
    });
    await say("This flight was scored from an uploaded track, so the tracker has nothing to load.", { aside: true });
    await narrate("{Recalculate with new start time} scores the stored track again.", async () => {
      await page.getByRole("button", { name: "Recalculate with new start time" }).click();
      await recalculateDialog().waitFor();
      await page.waitForTimeout(800);
    });
    // The pilot's own time at the start point, in the browser's local time as the field takes it
    const entries: Record<string, unknown>[] = await (
      await page.request.get(`/api/v1/contests/${contestId}/navigationtasks/${taskId}/contestants/`)
    ).json();
    const lateEntry = entries.find((entry) => JSON.stringify(entry).includes(LATE.split(" ")[0])) as { gate_times: Record<string, string> };
    const startLocal = await page.evaluate((iso) => {
      const date = new Date(iso);
      const parts = [date.getMonth() + 1, date.getDate(), date.getHours(), date.getMinutes()].map((n) => String(n).padStart(2, "0"));
      return `${date.getFullYear()}-${parts[0]}-${parts[1]}T${parts[2]}:${parts[3]}`;
    }, lateEntry.gate_times["Start"]);
    await narrate("Give it {the start time he already had}.", async () => {
      await recalculateDialog().locator('input[type="datetime-local"]').fill(startLocal);
    });
    await narrate("Press {Recalculate}.", async () => {
      await recalculateDialog().getByRole("button", { name: "Recalculate" }).click();
      await recalculateDialog().waitFor({ state: "hidden" });
    });
    // ── Hidden: the recalculation runs in the background ──
    await startHidden();
    for (let attempt = 0; attempt < 30; attempt++) {
      await page.waitForTimeout(2000);
      await page.reload();
      await page.getByText("Contestants (2)").waitFor();
      await page.waitForTimeout(800);
      await openPenalties(LATE);
      const text = (await gateRow("WP 2").textContent()) ?? "";
      if (text.includes("12.0 points")) break;
      await closePenalties();
    }
    await endHidden();
    await narrate("After the recalculation, {WP 2} costs him twelve points: twelve seconds at one point each.", async () => {
      await highlight(gateRow("WP 2"), { durationMs: 4000 });
    });
    await say("Recalculate every flight that was scored before the change, so that all pilots are scored by the same rules.", { aside: true });
    await closePenalties();

    // ── Phase: back to standard ──
    await chapter("Back to standard");
    await startHidden();
    await page.getByRole("link", { name: "Scorecard" }).click();
    await page.getByText("Scoring parameters").waitFor();
    await card("Turning Point").waitFor();
    await page.waitForTimeout(1500);
    await endHidden();
    await narrate("Back in the scorecard, {the dot} shows which card holds a change, even when it is closed.", async () => {
      await highlight(card("Turning Point").locator("h3"), { durationMs: 3500 });
    });
    await narrate("{Reset gate} puts back the standard values of one kind of gate.", async () => {
      await highlight(card("Turning Point").getByRole("button", { name: "Reset gate" }), { durationMs: 3000 });
    });
    await narrate("{Reset to standard} does it for the whole scorecard.", async () => {
      await highlight(page.getByRole("button", { name: "Reset to standard" }), { durationMs: 3000 });
    });
    await say("A reset is a change like any other: recalculate the flights that are already scored.", { aside: true });
    await say("When you duplicate a task, the copy keeps the scorecard with your changes.", { aside: true });
  },
});

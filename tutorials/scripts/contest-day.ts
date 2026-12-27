import { defineTutorial } from "../src/runner/tutorial";

// Everything the video creates has a fictional name only this tutorial uses, and is in cleanUp
const CONTEST = "Larkspur Vale Fly-in";
const ROUTE = "Larkspur Vale Zigzag";
const TASK = "Morning precision";
// The calculation delay the task is made with
const DELAY = "15";
// The test flight with errors is this late at this gate
const TEST_GATE = "WP 3";
const TEST_SECONDS = "20";
// The third pilot of tutorial_flights flies the whole route two minutes late: the tower held him before take-off
const HELD_MINUTES = 2;
const HELD_PATH = `late:${HELD_MINUTES * 60}s`;

// The zigzag of the other organiser videos: it saves with no warning, and every turn is under 90 degrees (no procedure turns)
const VIEW = [60.8, 11.315, 12] as const;
const SP = [60.765, 11.12] as const;
const TP1 = [60.813, 11.203] as const;
const TP2 = [60.7815, 11.315] as const;
const TP3 = [60.83, 11.398] as const;
const FP = [60.7985, 11.51] as const;

const row = (name: string) => page.locator("tbody tr", { hasText: name }).first();
const contestantsTable = () => page.locator("table", { has: page.getByRole("columnheader", { name: "Wind" }) }).first();
const manage = () => page.getByText("Manage", { exact: true });
const testFlightsDialog = () => page.locator("dialog[open]", { has: page.getByRole("heading", { name: "Test flights" }) });
const updateDialog = () => page.locator("dialog[open]", { has: page.getByRole("heading", { name: "Update task details" }) });
const recalculateDialog = () => page.locator("dialog[open]", { has: page.getByRole("heading", { name: "Recalculate with new start time" }) });
const delayField = () => page.locator("label.form-control", { hasText: "Calculation delay (minutes)" });
const resultsTable = () => page.locator("table").first();
const crewRow = (name: string) => resultsTable().locator("tbody tr", { hasText: name });

export default defineTutorial({
  title: "On the day and after",
  subtitle: "Test flights before the day, the calculation delay and e-mails while the pilots fly, recalculating a flight and the results afterwards.",
  series: "For organisers",
  description: [
    "A contest day has three parts for the organiser: making sure the task scores as you expect before anyone flies, following the " +
      "pilots while they fly, and putting the results right afterwards. Air Sports Live Tracking scores every flight from its track as it " +
      "is flown, and the results table fills in by itself.",
    "This video is for organisers. It sets a calculation delay on a precision task, makes test flights that the site generates and scores, " +
      "and removes them again. It turns on the e-mails the contest managers get when a pilot starts and finishes, follows the field on the " +
      "live map, reads the results table, and recalculates a pilot who was held by the tower and started two minutes late.",
    "Test flights do not count against the contest's pilot limit, so you can try a task as often as you like before the day.",
  ],
  learn: [
    "Hold the live map back with a calculation delay, so that nobody on the ground can help a crew",
    "Make test flights, with and without errors, to see how a task scores, and remove them",
    "Get an e-mail when a contestant starts the task and when they finish, with their score",
    "Follow the field on the live map and read the results table",
    "Recalculate a flight that started late with permission, and see the results follow",
  ],
  links: [
    { label: "Your contests", url: "/?tab=editorContests" },
    { label: "Contest Manager Guide: operational controls", url: "airsports.no/docs/03_Contest_Manager_Guide" },
    { label: "The live map", url: "airsports.no/docs/15_Live_Map" },
    { label: "Results Service Guide", url: "airsports.no/docs/05_Results_Service_Guide" },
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
    await page.locator("label.form-control", { hasText: "Scorecard" }).getByText("FAI Precision 2020").waitFor();
    await delayField().scrollIntoViewIfNeeded();
    await page.waitForTimeout(1000);
    await endHidden();

    // ── Phase: the calculation delay, set when the task is made ──
    await say("Before the day, check that the task scores as you expect. On the day, follow the pilots. Afterwards, put the results right.", {
      aside: true,
    });
    await chapter("Calculation delay");
    await narrate("When you make the task, {Calculation delay} holds the live map back by that many minutes.", async () => {
      await highlight(delayField(), { durationMs: 3500 });
    });
    await narrate("Here we give it {fifteen minutes}.", async () => {
      await delayField().locator("input").fill(DELAY);
    });
    await say("Spectators then see every position and score a quarter of an hour late, so nobody on the ground can talk a crew through a gate.", {
      aside: true,
    });
    await say("The task's Update window has no field for the delay, so choose it now.", { aside: true });
    await narrate("{Show live feedback} lets pilots see their running score in the app. A delay holds that back too.", async () => {
      await highlight(page.locator("label", { hasText: "Show live feedback to pilots in the app" }), { durationMs: 3500 });
    });
    await narrate("{Create the task}.", async () => {
      await highlight(page.getByRole("button", { name: "Create navigation task" }), { durationMs: 1800 });
    });
    // ── Hidden: the task is made; its page ──
    await startHidden();
    await page.getByRole("button", { name: "Create navigation task" }).click();
    await page.getByRole("link", { name: TASK, exact: true }).waitFor();
    const taskHref = await page.getByRole("link", { name: TASK, exact: true }).getAttribute("href");
    const taskId = Number(taskHref!.match(/task\/(\d+)/)![1]);
    await page.goto(`/mission-dashboard/${contestId}/task/${taskId}`);
    await page.getByText("Contestants (0)").waitFor();
    await page.waitForTimeout(1500);
    await endHidden();

    // ── Phase: test flights ──
    await chapter("Test flights");
    await say("Nobody has flown this task yet. Test flights show how it scores before the day.", { aside: true });
    await narrate("Open {Manage}.", async () => {
      await manage().click();
      await page.waitForTimeout(500);
    });
    await narrate("Choose {Test flights}.", async () => {
      await page.getByRole("button", { name: "Test flights…" }).click();
      await testFlightsDialog().getByText("A flight without errors").waitFor();
      await page.waitForTimeout(800);
    });
    await narrate("{A flight without errors} flies the task perfectly.", async () => {
      await highlight(testFlightsDialog().locator("label", { hasText: "A flight without errors" }), { durationMs: 2500 });
    });
    await narrate("Tick {a flight with errors} as well.", async () => {
      await testFlightsDialog().getByLabel("A flight with errors").check();
      await testFlightsDialog().getByTestId("error-row").waitFor();
      await page.waitForTimeout(600);
    });
    await narrate("Its first error is {late or early at a gate}. Pick {the gate}.", async () => {
      await highlight(testFlightsDialog().getByTestId("error-row").locator("select").first(), { durationMs: 2000 });
      await testFlightsDialog().getByTestId("error-row").locator("select").nth(1).selectOption(TEST_GATE);
    });
    await narrate("Then {twenty seconds} late.", async () => {
      await testFlightsDialog().getByTestId("error-row").locator('input[type="number"]').fill(TEST_SECONDS);
    });
    await narrate("{Add error} would give the same flight more mistakes.", async () => {
      await highlight(testFlightsDialog().getByRole("button", { name: "Add error" }), { durationMs: 2500 });
    });
    await narrate("{The start time and air speed} are suggested from the task.", async () => {
      await highlight(testFlightsDialog().locator("label.form-control", { hasText: "Start time" }).locator("xpath=.."), { durationMs: 3000 });
    });
    await narrate("Press {Create test flights}.", async () => {
      await testFlightsDialog().getByRole("button", { name: "Create test flights" }).click();
      await testFlightsDialog().getByText("The test flights were created.").waitFor();
      await page.waitForTimeout(800);
    });
    await narrate("{The window} confirms what was made. Its details are technical, with the times in UTC.", async () => {
      await highlight(testFlightsDialog().getByRole("status", { name: "Created test flights" }), { durationMs: 3000 });
    });
    // ── Hidden: the flights are scored in the background ──
    await startHidden();
    await testFlightsDialog()
      .getByRole("list", { name: "Existing test flights" })
      .locator("li", { hasText: "Scored" })
      .nth(1)
      .waitFor({ timeout: 120000 });
    await testFlightsDialog().getByRole("list", { name: "Existing test flights" }).scrollIntoViewIfNeeded();
    await page.waitForTimeout(1200);
    await endHidden();
    await narrate("A minute later {both are scored}: nothing for the perfect flight, fifty-four points for the late one.", async () => {
      await highlight(testFlightsDialog().getByRole("list", { name: "Existing test flights" }), { durationMs: 4000 });
    });
    await say("Twenty seconds, less two seconds of grace, at three points a second: the scorecard does what you meant.", { aside: true });
    await narrate("{Close} the window.", async () => {
      await testFlightsDialog().locator('button[aria-label="Close"]').click();
      await page.waitForTimeout(800);
    });
    await narrate("The two flights are {marked as test flights} in the list.", async () => {
      await highlight(contestantsTable(), { durationMs: 3500 });
    });
    await say("They are scored like any pilot, and appear in the results. Remove them before the day.", { aside: true });
    await narrate("In {Manage}, open Test flights again.", async () => {
      await manage().click();
      await page.waitForTimeout(500);
      await page.getByRole("button", { name: "Test flights…" }).click();
      await testFlightsDialog().getByRole("button", { name: "Remove test flights" }).waitFor();
      await page.waitForTimeout(800);
    });
    await narrate("Press {Remove test flights}.", async () => {
      await testFlightsDialog().getByRole("button", { name: "Remove test flights" }).click();
    });
    await narrate("{Confirm}, and they are gone with their scores.", async () => {
      await testFlightsDialog().getByRole("button", { name: "Yes, remove" }).click();
      await testFlightsDialog().getByText("There are no test flights in this task.").waitFor();
      await page.waitForTimeout(800);
    });
    await testFlightsDialog().locator('button[aria-label="Close"]').click();
    await page.waitForTimeout(600);

    // ── Phase: e-mails to the managers ──
    await chapter("E-mails on the day");
    await narrate("In {Manage}, choose Update.", async () => {
      await manage().click();
      await page.waitForTimeout(500);
      await page.getByRole("button", { name: "Update", exact: true }).click();
      await updateDialog().getByText("E-mail the contest managers").waitFor();
      await page.waitForTimeout(600);
    });
    await narrate("{E-mail the contest managers} is for tasks the pilots fly on their own, at different times.", async () => {
      await highlight(updateDialog().locator("fieldset", { hasText: "E-mail the contest managers" }), { durationMs: 3500 });
    });
    await narrate("Tick {when a contestant starts}: the e-mail has a link to the live map.", async () => {
      await updateDialog().getByLabel("When a contestant starts the task").check();
    });
    await narrate("Tick {when a contestant has finished}: about a minute after landing, the e-mail gives the score.", async () => {
      await updateDialog().getByLabel("When a contestant has finished, with their score").check();
    });
    await say("Everybody who can manage the contest gets them, except a manager who is flying. Test flights send none.", { aside: true });
    await narrate("Press {Save}.", async () => {
      await updateDialog().getByRole("button", { name: "Save" }).click();
      await updateDialog().waitFor({ state: "hidden" });
      await page.waitForTimeout(800);
    });

    // ── Hidden: three pilots fly the task; the third is held by the tower and flies everything two minutes late ──
    await startHidden();
    const flown = await backend(
      "tutorial_flights",
      [
        "--owner", account.email, "--task", TASK, "--contest", CONTEST, "--flights", "3",
        "--recipe", "paths", "--paths", `WP 2:14s;${HELD_PATH}`, "--json",
      ],
      { timeoutMs: 300000 },
    );
    const held = flown.contestants[2] as { id: number; name: string };
    const heldName: string = held.name;
    await page.goto(`${flown.replay_path_busy ?? flown.replay_path}&speed=12`);
    await page.locator(".leaflet-container").waitFor();
    await page.getByRole("list", { name: "Ranking" }).waitFor();
    await page.waitForTimeout(2500);
    await endHidden();

    // ── Phase: the live map ──
    await chapter("The live map");
    await say("The day has been flown: three pilots, a few minutes apart. This is the live map in replay.", { wait: false, aside: true });
    await pause(6000);
    await say("Live, with the delay, every aircraft would be fifteen minutes behind its real place, scores included.", { wait: false, aside: true });
    await pause(6000);
    await highlight(page.getByRole("list", { name: "Ranking" }), { durationMs: 5000, wait: false });
    await say("The ranking follows the scores as the gates are passed. Fewest points wins in precision.", { wait: false, aside: true });
    await pause(6500);

    // ── Hidden: the results table ──
    await startHidden();
    await page.goto(`/mission-dashboard/${contestId}/results`);
    await crewRow(heldName.split(" ")[0]).waitFor();
    await page.waitForTimeout(1500);
    await endHidden();

    // ── Phase: results ──
    await chapter("Results");
    await narrate("{The results table} fills in by itself as each flight is scored.", async () => {
      await highlight(resultsTable(), { durationMs: 3500 });
    });
    await narrate("{The task's column} holds the navigation score, and Sigma the total of all tasks.", async () => {
      await highlight(resultsTable().locator("th", { hasText: TASK }), { durationMs: 3500 });
    });
    await narrate(`${heldName.split(" ")[0]} has {five hundred points}: every gate missed by two minutes.`, async () => {
      await highlight(crewRow(heldName.split(" ")[0]), { durationMs: 3500 });
    });
    await say("The tower held her before take-off, and the jury agreed she could start two minutes late.", { aside: true });
    await narrate("{Full screen} is for the screen in the clubhouse, and {Export CSV} for a spreadsheet.", async () => {
      await highlight(page.getByRole("button", { name: "Full screen" }), { durationMs: 2000 });
      await highlight(page.getByRole("link", { name: "Export CSV" }), { durationMs: 2000 });
    });

    // ── Phase: recalculation ──
    await startHidden();
    await page.goto(`/mission-dashboard/${contestId}/task/${taskId}`);
    await page.getByText("Contestants (3)").waitFor();
    await page.waitForTimeout(1200);
    await endHidden();
    await chapter("Recalculation");
    await narrate("On the task page, open her {Actions}.", async () => {
      await row(heldName).getByText("Actions").click();
      await page.waitForTimeout(400);
    });
    await narrate("{Recalculate live track} loads a tracked flight from the tracker again, and scores it.", async () => {
      await highlight(page.getByRole("button", { name: "Recalculate live track" }), { durationMs: 3500 });
    });
    await narrate("{Upload GPX} scores a track from the pilot's own logger, when a tracker failed.", async () => {
      await highlight(page.getByRole("button", { name: "Upload GPX" }), { durationMs: 3000 });
    });
    await narrate("{Recalculate with new start time} scores the same track against another start time.", async () => {
      await page.getByRole("button", { name: "Recalculate with new start time" }).click();
      await recalculateDialog().waitFor();
      await page.waitForTimeout(800);
    });
    // The pilot's own time at the start point, in the browser's local time as the field takes it, moved by the held minutes
    const entries: Record<string, unknown>[] = await (
      await page.request.get(`/api/v1/contests/${contestId}/navigationtasks/${taskId}/contestants/`)
    ).json();
    const heldEntry = entries.find((entry) => entry.id === held.id) as { gate_times: Record<string, string> };
    const newStart = await page.evaluate(
      ([iso, minutes]) => {
        const date = new Date(new Date(iso as string).getTime() + (minutes as number) * 60000);
        const parts = [date.getMonth() + 1, date.getDate(), date.getHours(), date.getMinutes()].map((n) => String(n).padStart(2, "0"));
        return `${date.getFullYear()}-${parts[0]}-${parts[1]}T${parts[2]}:${parts[3]}`;
      },
      [heldEntry.gate_times["Start"], HELD_MINUTES],
    );
    await narrate("Give it {her start time, two minutes later}.", async () => {
      await recalculateDialog().locator('input[type="datetime-local"]').fill(newStart);
    });
    await narrate("Press {Recalculate}.", async () => {
      await recalculateDialog().getByRole("button", { name: "Recalculate" }).click();
      await recalculateDialog().waitFor({ state: "hidden" });
    });
    await say("Her flight is scored again in the background, from the positions already stored.", { aside: true });
    // ── Hidden: the recalculation runs; the results table ──
    await startHidden();
    await page.goto(`/mission-dashboard/${contestId}/results`);
    for (let attempt = 0; attempt < 40; attempt++) {
      await crewRow(heldName.split(" ")[0]).waitFor();
      const text = (await crewRow(heldName.split(" ")[0]).textContent()) ?? "";
      if (!/500/.test(text) && /\d/.test(text.replace(heldName, ""))) break;
      await page.waitForTimeout(2000);
      await page.reload();
    }
    await page.waitForTimeout(1500);
    await endHidden();
    await narrate("In the results, {her row} now follows the new start time.", async () => {
      await highlight(crewRow(heldName.split(" ")[0]), { durationMs: 4000 });
    });
    await say("Recalculating never sends the start and finish e-mails again.", { aside: true });

    // ── Phase: publishing ──
    await chapter("Publishing");
    await startHidden();
    await page.goto(`/mission-dashboard/${contestId}/task/${taskId}`);
    await page.getByText("Contestants (3)").waitFor();
    await page.waitForTimeout(1200);
    await endHidden();
    await narrate("Who sees the live map and the results is set by {Visibility}.", async () => {
      await highlight(page.getByText("Visibility:").locator("xpath=.."), { durationMs: 3500 });
    });
    await say("While the task is private, only you and your helpers see them. Make it public when the results may be seen.", { aside: true });
  },
});

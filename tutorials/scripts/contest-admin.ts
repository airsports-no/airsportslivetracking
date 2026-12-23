import { defineTutorial } from "../src/runner/tutorial";

// Everything the video creates has a fictional name only this tutorial uses, and is in cleanUp
const CONTEST = "Lakeside Spring Fly-In";
const ROUTE = "Lakeside Zigzag";
const TASK_A = "Morning precision";
const TASK_B = "Afternoon precision";
const TASK_C = "Evening precision";
// A helper with flair, made by the development-only tutorial_account command (an ordinary account, fictional e-mail address)
const HELPER_EMAIL = "helper@demo.invalid";
const HELPER_FIRST = "Nimbus";
const HELPER_LAST = "Tailwind";
// The flights the video gives the entries must be over when they are generated: before 08:00 the video uses yesterday (the site accepts it)
const DAY = new Date().getHours() < 8 ? -1 : 0;

// A zigzag of four legs of 3.8 NM with turns of 80 degrees, the route of the other first-task videos: it saves with no warning
const VIEW = [60.8, 11.315, 12] as const;
const SP = [60.765, 11.12] as const;
const TP1 = [60.813, 11.203] as const;
const TP2 = [60.7815, 11.315] as const;
const TP3 = [60.83, 11.398] as const;
const FP = [60.7985, 11.51] as const;

// The card of a part of the contest page, found by its heading
const card = (heading: string | RegExp) =>
  page.locator(".card", { has: page.getByRole("heading", typeof heading === "string" ? { name: heading, exact: true } : { name: heading }) }).last();
const duplicateDialog = () => page.locator("div", { has: page.getByRole("heading", { name: "Duplicate task" }) }).last();
// The access panel's row of navigation tasks shows no number on this site (the page prints an empty count: a finding), so the row is left out of the picture
const hideTasksRow = () =>
  page.addStyleTag({ content: "div.opacity-70.mt-2, div.opacity-70.mt-2 + div.font-semibold { display: none !important; }" });
const taskCard = (name: string) => page.locator(".card", { has: page.getByRole("link", { name }) }).last();

export default defineTutorial({
  title: "Running a contest",
  subtitle: "What the contest page holds and what you control from it: settings, visibility, helpers, several tasks and the overall result.",
  series: "For organisers",
  next: "Teams and pilots",
  description: [
    "A contest in Air Sports Live Tracking is the event: a name, dates, a time zone and a place, and everything that hangs on them. It holds the navigation tasks that " +
      "are flown, the teams that take part and the results. A new contest is private, and you decide later who may see it, who may take part and who may help you run it.",
    "This video is for an organiser who has made a first task and now wants to run a real club event. It makes a contest, walks down the contest page, and opens the contest " +
      "settings and the visibility choice. It adds a helper with the permissions window, adds a second task, duplicates a task and shows how the tasks add up to the overall result. " +
      "It then sends a message to the pilots, shows the Hangar Flyer poster for pilots to sign up with, and reads the access and limits panel.",
    "The set-up list on the contest page tells you what is still left to do, so you can always see where you are.",
  ],
  learn: [
    "Make a contest with its time zone, dates and place, and know what can be changed later",
    "Read the contest page: leaderboard, teams, set-up list, tasks and limits",
    "Choose who can see and join a contest: private or public",
    "Give a helper the right to view, manage or delete a contest",
    "Add and duplicate tasks, and set how the tasks make the overall result",
    "Send a message to the pilots and find the Hangar Flyer poster",
    "Read the access and limits panel",
  ],
  links: [
    { label: "Create a contest", url: "/display/contest/create/" },
    { label: "Your contests", url: "/?tab=editorContests" },
    { label: "Contest Manager Guide", url: "airsports.no/docs/03_Contest_Manager_Guide" },
    { label: "Your first contest in 15 minutes", url: "airsports.no/docs/12_First_Contest_in_15_Minutes" },
    { label: "How ASLT works", url: "airsports.no/docs/00_How_ASLT_Works" },
    { label: "Squadrons", url: "airsports.no/docs/13_Squadrons" },
    { label: "Series", url: "airsports.no/docs/14_Series" },
  ],
  cleanUp: {
    routes: [ROUTE],
    contests: [CONTEST],
  },
  startUrl: "/display/contest/create/",
  async run() {
    const START = `${day(DAY)}T06:00`;
    const FINISH = `${day(DAY)}T18:00`;
    // ── Hidden: the helper's account and the route the tasks use, then the contest form ──
    await startHidden();
    await backend("tutorial_account", ["--email", HELPER_EMAIL, "--first-name", HELPER_FIRST, "--last-name", HELPER_LAST]);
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
    await page.locator(".leaflet-tile-loaded").first().waitFor();
    await page.waitForTimeout(800);
    await endHidden();

    // ── Phase: The contest form ──
    await chapter("A contest is the event");
    await say("A contest is the event. Its tasks, teams, results and settings all hang on it.", { aside: true });
    await narrate("Give it {a name and the dates} it runs.", async () => {
      await page.getByRole("textbox", { name: "Name" }).fill(CONTEST);
      await page.locator("#id_start_time").fill(START);
      await page.locator("#id_finish_time").fill(FINISH);
    });
    await narrate("The {time zone} sets how every time in the contest is read.", async () => {
      await highlight(page.locator("#id_time_zone"), { durationMs: 3500 });
    });
    await narrate("The {map} starts at your last contest's place. Click it to move the pin.", async () => {
      await page.locator(".leaflet-container").scrollIntoViewIfNeeded();
      await highlight(page.locator(".leaflet-container"), { durationMs: 3500 });
    });
    await narrate("All of it can be changed later. Press {Submit}.", async () => {
      await highlight(page.locator("#submit-id-submit"), { durationMs: 1800 });
    });

    // Hidden: the contest is made, and a task with three flown pilots is added so that the page has something to show
    await startHidden();
    await page.locator("#submit-id-submit").click();
    await page.waitForURL(/\/mission-dashboard\/\d+/);
    const contestId = Number(page.url().match(/mission-dashboard\/(\d+)/)![1]);
    await page.getByText(CONTEST, { exact: true }).first().waitFor();
    await page.getByRole("button", { name: "Add navigation task" }).first().click();
    const makeTask = async (name: string, selfManagement: boolean) => {
      await page.getByRole("combobox", { name: "Task type Choose a task type" }).click();
      await page.locator(".my-react-select__option").getByText("Precision", { exact: true }).click();
      await page.getByRole("combobox", { name: /Route/ }).focus();
      await page.keyboard.insertText(ROUTE);
      await page.locator(".my-react-select__option").getByText(ROUTE, { exact: true }).click();
      await page.getByRole("textbox", { name: "Name" }).fill(name);
      await page.getByRole("textbox", { name: "Start time" }).fill(START);
      await page.getByRole("textbox", { name: "Finish time" }).fill(FINISH);
      if (selfManagement) await page.getByLabel(/Allow self-management/).check();
      await page.getByRole("button", { name: "Create navigation task" }).click();
    };
    await makeTask(TASK_A, true);
    await page.getByRole("link", { name: TASK_A, exact: true }).waitFor();
    await backend("tutorial_flights", ["--owner", account.email, "--task", TASK_A, "--contest", CONTEST, "--flights", "3", "--json"]);
    await page.goto(`/mission-dashboard/${contestId}`);
    await page.getByRole("link", { name: TASK_A, exact: true }).waitFor();
    await page.getByText("Registered teams").waitFor();
    await page.waitForTimeout(1500);
    await hideTasksRow();
    await endHidden();

    // ── Phase: The contest page ──
    await chapter("The contest page");
    await say("This is the contest page, with a task and three pilots added in the background.", { aside: true });
    const leaderboard = page.getByRole("heading", { name: "Leaderboard" }).locator("xpath=../following-sibling::div[1]");
    await narrate("At the top are {the name, dates, place and time zone}. The lock means private.", async () => {
      await highlight(page.getByRole("heading", { name: CONTEST }).locator("xpath=.."), { durationMs: 3500 });
    });
    await narrate("These buttons are {yours as the organiser}.", async () => {
      await highlight(page.getByRole("button", { name: "Contest settings" }).first().locator("xpath=.."), { durationMs: 3500 });
    });
    await narrate("{The leaderboard} is the overall result of the contest.", async () => {
      await highlight(leaderboard, { durationMs: 3500 });
    });
    await narrate("{The set-up list} is your guide. It ticks itself off.", async () => {
      await highlight(card(/^Set up your contest/), { durationMs: 3500 });
    });
    await narrate("The next item is {who can see the contest}. Scheduling has its own video.", async () => {
      await highlight(page.getByText("Decide who can see the contest").locator("xpath=../.."), { durationMs: 3500 });
    });
    await narrate("Then {the tasks}: a status, a lock when private, and the live map.", async () => {
      await highlight(taskCard(TASK_A), { durationMs: 3500 });
    });

    // ── Phase: Contest settings ──
    await chapter("Contest settings");
    const modal = page.locator("#app-portal-root");
    await narrate("{Contest settings} has the fields of the form again.", async () => {
      await page.getByRole("button", { name: "Contest settings" }).first().click();
    });
    await narrate("The name, time zone and place can all be changed later.", async () => {
      await highlight(modal.getByText("Contest name", { exact: true }).locator("xpath=.."), { durationMs: 4000 });
    });
    await narrate("Set the time zone before you schedule start times.", async () => {
      await highlight(modal.getByText("Start time", { exact: true }).locator("xpath=../.."), { durationMs: 3000 });
    });

    // ── Phase: Who can see it ──
    await chapter("Who can see it");
    await narrate("At the top of the window is {Publicity}. A new contest is private.", async () => {
      await modal.getByText("Publicity", { exact: true }).scrollIntoViewIfNeeded();
      await highlight(modal.getByText("Publicity", { exact: true }).locator("xpath=.."), { durationMs: 3500 });
    });
    await say("Private means only people you give access to can see it and take part, but not change anything.", { aside: true });
    await narrate("Press {public}.", async () => {
      await modal.getByRole("button", { name: /^public/ }).click();
      await page.getByRole("heading", { name: "Contest settings" }).waitFor({ state: "hidden" });
    });
    await narrate("The lock becomes {a globe}. Everybody can see it now, logged in or not, and it is listed on the dashboard.", async () => {
      await highlight(page.getByRole("heading", { name: CONTEST }).locator("xpath=.."), { durationMs: 3500 });
    });
    await narrate("For this video, {open the settings} again.", async () => {
      await page.getByRole("button", { name: "Contest settings" }).first().click();
    });
    await narrate("And make it {private} once more.", async () => {
      await modal.getByRole("button", { name: /^private/ }).click();
      await page.getByRole("heading", { name: "Contest settings" }).waitFor({ state: "hidden" });
    });
    await say("A task has its own visibility. Making a task public makes its contest public, and making the contest private makes its tasks private.", { aside: true });
    await narrate("{This warning} says pilots cannot book yet, as the task and contest are private.", async () => {
      await taskCard(TASK_A).scrollIntoViewIfNeeded();
      await highlight(taskCard(TASK_A).getByRole("alert"), { durationMs: 3500 });
    });

    // ── Phase: Who can help ──
    await chapter("Who can help");
    await page.locator("main").evaluate((el) => el.scrollTo(0, 0));
    await narrate("{Permissions} shows who has access. You are on it already.", async () => {
      await page.getByRole("button", { name: /^Permissions/ }).click();
      await highlight(card("Permissions").locator("div.rounded-lg").first(), { durationMs: 4000 });
    });
    await narrate("To add a helper, {search by name or e-mail address}.", async () => {
      await modal.locator(".my-react-select__control").first().click();
      await page.keyboard.insertText(HELPER_EMAIL);
      await modal.getByText(`${HELPER_FIRST} ${HELPER_LAST}`).first().click();
    });
    await narrate("Then {choose what they may do}.", async () => {
      await modal.locator("select:has(option[value='view']):not(:has(option[value='nothing']))").selectOption("change");
      await highlight(modal.locator("select:has(option[value='view']):not(:has(option[value='nothing']))"), { durationMs: 2500 });
    });
    await say("View and take part lets a pilot see a private contest and fly in it. Manage lets a helper change it, its tasks and teams. Manage and delete adds deleting it. Only organisers can be given manage.", { aside: true });
    await narrate("Press {Add}.", async () => {
      await modal.getByRole("button", { name: "Add", exact: true }).click();
      await card("Permissions").getByText(`${HELPER_FIRST} ${HELPER_LAST}`).waitFor();
      await page.mouse.move(1500, 960);
    });
    await say("The helper is on the list, and the count has gone up. You can change a level or remove somebody here.", { aside: true });
    await narrate("{Squadrons} share a private contest with a whole club, and {Series} make it one leg of a cup. Both are in the documentation.", async () => {
      await highlight(card("Squadrons"), { durationMs: 3000 });
      await highlight(card("Series"), { durationMs: 3000 });
    });
    await modal.getByRole("button", { name: "✕" }).click();

    // ── Phase: Several tasks ──
    await chapter("Several tasks, one result");
    await say("A contest holds as many tasks as the event needs.", { aside: true });
    await narrate("Press {Add navigation task}.", async () => {
      await page.getByRole("button", { name: "Add navigation task" }).first().click();
    });
    await narrate("Choose {Precision} as the type.", async () => {
      await page.getByRole("combobox", { name: "Task type Choose a task type" }).click();
      await page.locator(".my-react-select__option").getByText("Precision", { exact: true }).click();
    });
    await narrate("Pick {the route}.", async () => {
      await page.getByRole("combobox", { name: /Route/ }).focus();
      await page.keyboard.insertText(ROUTE);
      await page.locator(".my-react-select__option").getByText(ROUTE, { exact: true }).click();
    });
    await narrate("Give it {a name}.", async () => {
      await page.getByRole("textbox", { name: "Name" }).fill(TASK_B);
    });
    await narrate("Then {the time} it starts, and {the time} it finishes.", async () => {
      await page.getByRole("textbox", { name: "Start time" }).fill(START);
      await page.getByRole("textbox", { name: "Finish time" }).fill(FINISH);
    });
    await narrate("Tick {Allow self-management}.", async () => {
      await page.getByLabel(/Allow self-management/).check();
    });
    await narrate("Press {Create navigation task}.", async () => {
      await highlight(page.getByRole("button", { name: "Create navigation task" }), { durationMs: 1800 });
    });
    await startHidden();
    await page.getByRole("button", { name: "Create navigation task" }).click();
    await taskCard(TASK_B).waitFor();
    await page.waitForTimeout(800);
    await endHidden();
    const taskBHref = await page.getByRole("link", { name: TASK_B, exact: true }).getAttribute("href");
    const taskBId = Number(taskBHref!.match(/task\/(\d+)/)![1]);

    // The same task again is a copy of this one. Hidden: the page of the task loads
    await narrate("To repeat a task, open {it}.", async () => {
      await highlight(page.getByRole("link", { name: TASK_B, exact: true }), { durationMs: 1800 });
    });
    await startHidden();
    await page.getByRole("link", { name: TASK_B, exact: true }).click();
    await page.getByText("Manage", { exact: true }).waitFor();
    await page.getByText("Contestants (0)").waitFor();
    await page.waitForTimeout(800);
    await endHidden();
    await narrate("The {Manage menu} has the task's other tools. Flight orders and batch changes have their own videos.", async () => {
      await page.getByText("Manage", { exact: true }).click();
    });
    await narrate("{Duplicate} makes a copy.", async () => {
      await page.getByText("Duplicate…").click();
      await page.getByRole("heading", { name: "Duplicate task" }).waitFor();
    });
    await say("The copy starts private and without pilots.", { aside: true });
    await narrate("Name {the copy}, and pick its route.", async () => {
      const dialog = page.locator("div", { has: page.getByRole("heading", { name: "Duplicate task" }) }).last();
      await dialog.getByLabel("Name").fill(TASK_C);
      const route = await dialog.locator("select option", { hasText: ROUTE }).first().getAttribute("value");
      await dialog.getByLabel("Route").selectOption({ value: route! });
    });
    await narrate("Then press {Duplicate}.", async () => {
      await highlight(duplicateDialog().getByRole("button", { name: "Duplicate", exact: true }), { durationMs: 1800 });
    });
    await startHidden();
    await duplicateDialog().getByRole("button", { name: "Duplicate", exact: true }).click();
    await page.getByRole("heading", { name: TASK_C }).waitFor();
    await page.waitForTimeout(800);
    await endHidden();
    await say("The copy is another task of the same contest, so it adds to the overall result.", { aside: true });

    // Hidden: the same three teams fly the second task too, so that the overall result has something to add up
    await startHidden();
    await page.goto(`/mission-dashboard/${contestId}/task/${taskBId}`);
    await page.getByText("Contestants (0)").waitFor();
    const times = ["06:30", "06:50", "07:10"];
    for (let i = 0; i < 3; i++) {
      await page.getByRole("button", { name: "Quick Add" }).click();
      const team = await page.getByLabel("Team").locator("option").nth(i).getAttribute("value");
      await page.getByLabel("Team").selectOption({ value: team! });
      await page.getByLabel("Time at starting point").fill(`${day(DAY)}T${times[i]}`);
      await page.getByRole("button", { name: "Create", exact: true }).click();
      await page.getByText(`Contestants (${i + 1})`).waitFor();
    }
    const entries: { id: number }[] = await (await page.request.get(`/api/v1/contests/${contestId}/navigationtasks/${taskBId}/contestants/`)).json();
    for (const entry of entries) {
      await backend("tutorial_flights", [
        "--owner", account.email, "--task", TASK_B, "--contest", CONTEST, "--contestant", String(entry.id), "--recipe", "typical", "--seed", String(entry.id), "--json",
      ]);
    }
    await page.goto(`/mission-dashboard/${contestId}`);
    await page.getByRole("link", { name: TASK_C, exact: true }).waitFor();
    await page.waitForTimeout(1500);
    await hideTasksRow();
    await endHidden();
    await narrate("{The leaderboard} now adds the two flown tasks.", async () => {
      await highlight(leaderboard, { durationMs: 4000 });
    });
    await narrate("{View Full Results} shows a column for each task, and the total.", async () => {
      await page.getByRole("link", { name: "View Full Results" }).click();
      await page.getByText("Σ").first().waitFor();
    });
    // The results page is the result of the line: time to look at it before going back
    await pause(3500);
    await page.getByRole("link", { name: "Back to contest" }).or(page.getByRole("button", { name: "Back to contest" })).click();
    await page.getByRole("link", { name: TASK_C, exact: true }).waitFor();

    await narrate("How tasks add up is set in {Contest settings}.", async () => {
      await highlight(page.getByRole("button", { name: "Contest settings" }).first(), { durationMs: 1800 });
    });
    // The dialog takes a moment to open: the click is untied and the next line starts on the open dialog
    await page.getByRole("button", { name: "Contest settings" }).first().click();
    await modal.getByText("Overall result", { exact: true }).waitFor();
    await narrate("{Overall result} is the sum of scores, or {points for the place in each task}.", async () => {
      await modal.getByText("Overall result", { exact: true }).scrollIntoViewIfNeeded();
      await highlight(modal.locator("select").filter({ has: page.locator("option", { hasText: "Sum of task scores" }) }), { durationMs: 2500 });
      await modal.locator("select").filter({ has: page.locator("option", { hasText: "Sum of task scores" }) }).selectOption("standings_points");
    });
    await narrate("The points table is yours to set. Press {Save settings}.", async () => {
      await highlight(modal.getByText(/Points for first, second, third/).locator("xpath=.."), { durationMs: 3500 });
      await modal.getByRole("button", { name: "Save settings" }).click();
      await page.getByRole("heading", { name: "Contest settings" }).waitFor({ state: "hidden" });
    });
    await narrate("In {View Full Results} each task now shows place and points.", async () => {
      await page.getByRole("link", { name: "View Full Results" }).click();
      await page.getByText(/Overall result by standings points/).waitFor();
      await highlight(page.getByText(/Overall result by standings points/), { durationMs: 3500 });
    });
    await say("The highest total wins. The day itself, with test flights and recalculation, has its own video.", { aside: true });
    // Hidden: back to the contest page, loaded afresh so that its leaderboard has the new totals
    await startHidden();
    await page.goto(`/mission-dashboard/${contestId}`);
    await page.getByRole("link", { name: TASK_C, exact: true }).waitFor();
    await page.waitForTimeout(1500);
    await hideTasksRow();
    await endHidden();

    // ── Phase: Telling the pilots ──
    await chapter("Telling the pilots");
    await narrate("{Message the pilots} sends a notice to the app for 24 hours, for example a new briefing time.", async () => {
      await card("Message the pilots").scrollIntoViewIfNeeded();
      await highlight(card("Message the pilots"), { durationMs: 3500 });
    });
    await narrate("Write {the message}, and choose who gets it: everybody, or one task's crews.", async () => {
      await page.getByLabel("Message to the pilots").fill("Briefing moved to 08:30 in the club house");
    });
    await narrate("Then press {Send}.", async () => {
      await page.getByRole("button", { name: "Send", exact: true }).click();
      await card("Message the pilots").getByText(/Sent\./).waitFor();
    });
    await say("No demo pilot has the app, so nobody was reached by push.", { aside: true });
    await narrate("A self-managed task also has a {Hangar Flyer}.", async () => {
      await taskCard(TASK_A).scrollIntoViewIfNeeded();
      await highlight(taskCard(TASK_A).getByRole("link", { name: "Hangar Flyer" }), { durationMs: 3000 });
    });
    const flyerPath = await taskCard(TASK_A).getByRole("link", { name: "Hangar Flyer" }).getAttribute("href");
    await startHidden();
    await showPdf(flyerPath!, { width: "page" });
    await endHidden();
    await narrate("A poster for the hangar wall: pilots scan the code and follow {these steps}. The sign-up video shows them.", async () => {
      await zoomPdf(1, { y: 0.44, height: 0.26, x: 0.04, width: 0.92 });
    });
    // Back to the contest page for the last chapter
    await startHidden();
    await page.goto(`/mission-dashboard/${contestId}`);
    await page.getByRole("link", { name: TASK_C, exact: true }).waitFor();
    await page.waitForTimeout(1200);
    await hideTasksRow();
    await endHidden();

    // ── Phase: Limits ──
    await chapter("Access and limits");
    await narrate("{Access and limits} shows the tier, and where it comes from: free, a club pass or an event token.", async () => {
      await card("Access & limits").scrollIntoViewIfNeeded();
      await highlight(card("Access & limits"), { durationMs: 4500 });
    });
    await narrate("{Competing pilots} counts pilots who have started a flight, against the tier's limit. Here there is none.", async () => {
      await highlight(page.getByText("Competing pilots").locator("xpath=.."), { durationMs: 3500 });
    });
    await say("Started pilots stay counted. Your own team and test flights do not. At the limit, a token panel appears.", { aside: true });
    await narrate("Below, {the danger zone} deletes the contest. It asks first.", async () => {
      await highlight(page.locator(".card", { has: page.getByRole("heading", { name: "Danger zone" }) }), { durationMs: 3500 });
    });

    // ── Phase: What next ──
    await chapter("What comes next");
    await say("That is the contest page. Next come the teams: adding them, importing a list, and letting pilots register. After that, scheduling the start list.", { aside: true });
  },
});

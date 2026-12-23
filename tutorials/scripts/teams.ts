import { defineTutorial } from "../src/runner/tutorial";

// Everything the video creates has a fictional name only this tutorial uses, and is in cleanUp or removed by tutorial_remove_people
const CONTEST = "Lakeside Autumn Rally";
const ROUTE = "Lakeside Teams Zigzag";
const TASK = "Saturday precision";
// The people, the aircraft and the club the team form makes. They stay in the database when the contest is deleted, so the first
// hidden part removes them by these exact names (display/management/commands/tutorial_remove_people.py, development only)
const AIRCRAFT_TEAM = "LN-ZQ1";
const AIRCRAFT_OWN = "LN-ZQ2";
const CLUB = "Lakeside Loop Flyers";
// A seeded fictional pilot without an account (Starmoen Training Day), found by name; and the helper account of the contest video, found by address
const PILOT_NAME = "Tilda Tailwheel";
const COPILOT_EMAIL = "helper@demo.invalid";
const COPILOT_NAME = "Nimbus Tailwind";
const REMOVED_NAME = "Wanda Windsock";
// The seeded fictional contest with ten teams, found by typing its whole name
const SOURCE_CONTEST = "Starmoen Open";
const TRACKER_ID = "FLY-0417";
// The teams of the file import: fictional pilots, addresses that cannot receive mail and registrations only this video uses. The hidden
// start removes them, because people, aircraft and clubs outlive the contest
const FILE_TEAMS = [
  { first: "Rudy", last: "Rudder", aircraft: "LN-ZQ3", type: "Piper PA-28", airspeed: 90 },
  { first: "Wendy", last: "Winglet", aircraft: "LN-ZQ4", type: "Cessna 172", airspeed: 95 },
  { first: "Percy", last: "Propwash", aircraft: "LN-ZQ5", type: "Robin DR400", airspeed: 100 },
];
const fileEmail = (team: { first: string; last: string }) => `${team.first}.${team.last}@demo.invalid`.toLowerCase();
const TEAMS_FILE = [
  "pilot_first_name,pilot_last_name,pilot_email,aircraft_registration,aircraft_type,club,airspeed",
  ...FILE_TEAMS.map((t) => [t.first, t.last, fileEmail(t), t.aircraft, t.type, CLUB, t.airspeed].join(",")),
].join("\n") + "\n";

// The route of the other first-task videos: it saves with no warning
const VIEW = [60.8, 11.315, 12] as const;
const SP = [60.765, 11.12] as const;
const TP1 = [60.813, 11.203] as const;
const TP2 = [60.7815, 11.315] as const;
const TP3 = [60.83, 11.398] as const;
const FP = [60.7985, 11.51] as const;

const modal = () => page.locator("#app-portal-root");
// One block of the team form, found by its heading
const section = (heading: string) =>
  modal().locator("div.rounded-lg", { has: page.locator("span.font-semibold", { hasText: new RegExp(`^${heading}$`) }) }).first();
const teamRow = (name: string) => page.locator("li", { hasText: name }).first();
const loadContest = async (contestId: number) => {
  await page.goto(`/mission-dashboard/${contestId}`);
  await page.getByText("Registered teams").waitFor();
  await page.waitForTimeout(1500);
};

export default defineTutorial({
  title: "Teams and pilots",
  subtitle: "How the people and aircraft get into a contest: adding a team, copying teams from another contest, importing them from a file, pilots registering themselves, tracking, and editing or removing a team.",
  series: "For organisers",
  next: "Scheduling the start list",
  description: [
    "A team in Air Sports Live Tracking is a crew and an aircraft: a pilot, an optional co-pilot, the aircraft, a club, the speed the team usually flies, and how its positions reach the " +
      "system. A team joins a contest once. After that you can put it on as many of the contest's tasks as you like, and each of those flights is called a contestant.",
    "This video is for an organiser who has made a contest and now needs to fill it. It adds a team by hand, finding the pilot and the co-pilot among the people already in the system, " +
      "and shows where the tracking is set. It copies the teams of an earlier contest, imports three teams from a spreadsheet file, lets a pilot register their own team, edits a team and removes another, and ends on the " +
      "task page where a team becomes a flight.",
    "Everything here is also open to the pilots themselves, so you can add only the teams that need help and let the rest register on their own.",
  ],
  learn: [
    "Add a team with its pilot, co-pilot, aircraft, club and airspeed",
    "Find a person in the system by name or by e-mail address, and know what a new person needs",
    "Choose how a team is tracked: the pilot's or co-pilot's app, or a hardware tracker",
    "Copy the teams of an earlier contest into this one",
    "Import teams from a spreadsheet saved as CSV, and check every row before it is saved",
    "Let pilots register their own team, and know what they need to see the contest",
    "Edit or remove a team, and know what happens to flights it already has",
    "See where a team becomes a contestant on a task",
  ],
  links: [
    { label: "Create a contest", url: "/display/contest/create/" },
    { label: "Your contests", url: "/?tab=editorContests" },
    { label: "Contest Manager Guide", url: "airsports.no/docs/03_Contest_Manager_Guide" },
    { label: "How ASLT works", url: "airsports.no/docs/00_How_ASLT_Works" },
    { label: "Your first contest in 15 minutes", url: "airsports.no/docs/12_First_Contest_in_15_Minutes" },
    { label: "Tracking devices", url: "airsports.no/docs/06_Tracking_Devices" },
    { label: "The Contestant Guide", url: "airsports.no/docs/02_Contestant_Guide" },
  ],
  cleanUp: {
    routes: [ROUTE],
    contests: [CONTEST],
  },
  startUrl: "/display/contest/create/",
  async run() {
    const START = `${day(0)}T06:00`;
    const FINISH = `${day(0)}T18:00`;
    // ── Hidden: what earlier runs left, the helper account, the route, the contest and its task ──
    await startHidden();
    await backend("tutorial_remove_people", [
      "--aeroplane", AIRCRAFT_TEAM, "--aeroplane", AIRCRAFT_OWN, "--club", CLUB,
      ...FILE_TEAMS.flatMap((t) => ["--aeroplane", t.aircraft, "--email", fileEmail(t)]),
    ]);
    await backend("tutorial_account", ["--email", COPILOT_EMAIL, "--first-name", "Nimbus", "--last-name", "Tailwind"]);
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
    await endHidden();

    // ── Phase: A team is a crew and an aircraft ──
    await say("A team is a crew and an aircraft. It joins the contest once, and then flies as many of the contest's tasks as you give it.", { aside: true });
    await narrate("{Registered teams} lists them. A new contest has none.", async () => {
      await highlight(page.locator(".card", { has: page.getByRole("heading", { name: "Registered teams" }) }).last(), { durationMs: 3500 });
    });

    // ── Phase: Add a team ──
    await chapter("Add a team");
    await narrate("Press {Add team}.", async () => {
      await page.getByRole("button", { name: "Add team" }).first().click();
      await page.getByRole("heading", { name: "Register a team" }).waitFor();
    });
    await narrate("The pilot comes first. {New} is for somebody the system has not met: {a name, an e-mail address and a photo}.", async () => {
      await section("Pilot").getByRole("tab", { name: "New" }).click();
      await highlight(section("Pilot"), { durationMs: 3000 });
    });
    await say("That person has no account yet. When the pilot signs up with the same address, their flights are theirs.", { aside: true });
    await narrate("Here, {search} for somebody who is already in the system. A name is enough.", async () => {
      await section("Pilot").getByRole("tab", { name: "Existing" }).click();
      await section("Pilot").getByRole("combobox").focus();
      await page.keyboard.insertText(PILOT_NAME);
      await page.locator(".my-react-select__option", { hasText: PILOT_NAME }).first().click();
    });
    await narrate("The co-pilot is optional. {A full e-mail address} finds exactly one person.", async () => {
      await section("Co-pilot").getByRole("tab", { name: "Existing" }).click();
      await section("Co-pilot").getByRole("combobox").focus();
      await page.keyboard.insertText(COPILOT_EMAIL);
      await page.locator(".my-react-select__option", { hasText: COPILOT_NAME }).first().click();
    });
    await narrate("Then {the aircraft}. A registration the system does not know is created, with its type and colour.", async () => {
      await section("Aeroplane").getByRole("combobox").focus();
      await page.keyboard.insertText(AIRCRAFT_TEAM);
      await page.keyboard.press("Enter");
      await section("Aeroplane").getByPlaceholder("Type (e.g. Cessna 172)").fill("Cessna 172");
      await section("Aeroplane").getByPlaceholder("Colour").fill("Yellow");
    });
    await narrate("And {the club}.", async () => {
      await section("Club").getByRole("combobox").first().focus();
      await page.keyboard.insertText(CLUB);
      await page.keyboard.press("Enter");
      await highlight(section("Club"), { durationMs: 2000 });
    });

    // ── Phase: How positions arrive ──
    await chapter("How positions arrive");
    await narrate("{Airspeed} is the team's usual speed. Flights you add later start from it.", async () => {
      await modal().getByLabel("Airspeed (knots)").fill("80");
    });
    await narrate("Tracking says where the positions come from. By default, {the pilot's phone} sends them with the app.", async () => {
      await highlight(modal().getByLabel("Tracking device"), { durationMs: 3500 });
    });
    await narrate("A {hardware tracker} needs its device number instead. Use it where nobody carries a phone.", async () => {
      await modal().getByLabel("Tracking device").selectOption("device");
      await modal().getByLabel("Tracker device ID").fill(TRACKER_ID);
      await highlight(modal().getByLabel("Tracker device ID"), { durationMs: 3000 });
    });
    await say("The tracking service says whose tracker it is: Airsports, or Flymaster.", { aside: true });
    await narrate("This crew has two phones, so {choose both}.", async () => {
      await modal().getByLabel("Tracking device").selectOption("pilot_app_or_copilot_app");
    });
    await narrate("Press {Register team}.", async () => {
      await modal().getByRole("button", { name: "Register team" }).click();
      await page.getByRole("heading", { name: "Register a team" }).waitFor({ state: "hidden" });
    });
    await narrate("{The team} is on the list.", async () => {
      await highlight(teamRow(PILOT_NAME), { durationMs: 3000 });
    });

    // ── Phase: Copy teams from another contest ──
    await chapter("Copy teams from another contest");
    await narrate("Many events reuse teams from an earlier one. {Copy from a contest} brings them over.", async () => {
      await highlight(page.getByRole("button", { name: "Copy from a contest" }), { durationMs: 2500 });
    });
    // Hidden: the panel loads the list of contests, which takes a while
    await startHidden();
    await page.getByRole("button", { name: "Copy from a contest" }).click();
    await page.getByText("Source contest", { exact: true }).waitFor({ timeout: 90000 });
    await endHidden();
    await narrate("Choose {the contest}.", async () => {
      await modal().getByRole("combobox").focus();
      await page.keyboard.insertText(SOURCE_CONTEST);
      await page.locator(".my-react-select__option", { hasText: SOURCE_CONTEST }).first().click();
    });
    await narrate("Press {Import teams}. Every team arrives with its aircraft, airspeed and tracking.", async () => {
      await modal().getByRole("button", { name: "Import teams" }).click();
      await modal().getByText(/teams? imported/).waitFor({ timeout: 60000 });
    });
    await narrate("{The panel} says how many came over. Teams that are already here are skipped, so copying again is safe.", async () => {
      await highlight(modal().locator(".alert").first(), { durationMs: 4000 });
    });
    await modal().getByRole("button", { name: "Close" }).click();
    await teamRow(REMOVED_NAME).waitFor();

    // ── Phase: Import teams from a file ──
    await chapter("Import teams from a file");
    await narrate("A list from a spreadsheet goes in with {Import from a file}.", async () => {
      await highlight(page.getByRole("button", { name: "Import from a file" }), { durationMs: 2500 });
    });
    await startHidden();
    await page.getByRole("button", { name: "Import from a file" }).click();
    await page.getByRole("heading", { name: "Import teams from a file" }).waitFor();
    await endHidden();
    await narrate("{The template} has the columns. Fill in one row per team and save it as CSV.", async () => {
      await highlight(page.getByRole("link", { name: "Download the template" }), { durationMs: 3500 });
    });
    await say("Each row needs the pilot's name and e-mail, the aircraft registration and the club. A co-pilot, airspeed and tracking are optional.", { aside: true });
    await narrate("Choose the file, then press {Check file}.", async () => {
      await page.getByLabel("Team file").setInputFiles({ name: "lakeside-teams.csv", mimeType: "text/csv", buffer: Buffer.from(TEAMS_FILE) });
      await page.getByRole("button", { name: "Check file" }).click();
      await page.getByTestId("check-summary").waitFor({ timeout: 60000 });
    });
    await narrate("{Every row} shows what would happen. Nothing is saved yet.", async () => {
      await highlight(page.getByTestId("check-summary").locator("xpath=../.."), { durationMs: 4500 });
    });
    await narrate("Press {Import 3 teams}.", async () => {
      await page.getByRole("button", { name: "Import 3 teams" }).click();
      await page.getByTestId("import-summary").waitFor({ timeout: 60000 });
    });
    await say("An address or a registration that is already known is reused as it is, so the same person is never made twice.", { aside: true });
    await page.getByRole("button", { name: "Close" }).click();
    await teamRow(`${FILE_TEAMS[0].first} ${FILE_TEAMS[0].last}`).waitFor();

    // ── Phase: Pilots register themselves ──
    await chapter("Pilots register themselves");
    await page.locator("main").evaluate((el) => el.scrollTo(0, 0));
    await narrate("Pilots can register their own team. They see {Register my team} on the contest page.", async () => {
      await highlight(page.getByRole("button", { name: "Register my team" }), { durationMs: 3000 });
    });
    // The dialog takes a moment: the click is untied and the next line is about the open dialog
    await page.getByRole("button", { name: "Register my team" }).click();
    await page.getByRole("heading", { name: /^Register for/ }).waitFor();
    await narrate("{They are the pilot}. They add a co-pilot if they have one, the aircraft, the speed and the club.", async () => {
      await highlight(modal().locator(".card", { has: page.getByRole("heading", { name: /^Register for/ }) }).first(), { durationMs: 3500 });
    });
    await narrate("The form is the same, only {shorter}.", async () => {
      await modal().locator("label.form-control", { hasText: "Aircraft Registration" }).getByRole("combobox").focus();
      await highlight(modal().locator("label.form-control", { hasText: "Aircraft Registration" }), { durationMs: 1500 });
      await page.keyboard.insertText(AIRCRAFT_OWN);
      await page.keyboard.press("Enter");
      await modal().locator("label.form-control", { hasText: "Club" }).getByRole("combobox").focus();
      await page.keyboard.insertText(CLUB);
      await page.keyboard.press("Enter");
      await highlight(modal().locator("label.form-control", { hasText: "Club" }), { durationMs: 2000 });
    });
    await narrate("Then {Register}.", async () => {
      await modal().getByRole("button", { name: "Register", exact: true }).click();
      await page.getByRole("heading", { name: /^Register for/ }).waitFor({ state: "hidden" });
      await page.getByRole("button", { name: "Withdraw" }).waitFor();
    });
    await say("To find the contest, pilots need it public or shared with them. To book their own flights, the task needs self-management. The sign-up video shows what a pilot does.", { aside: true });

    // ── Phase: Change or remove a team ──
    await chapter("Change or remove a team");
    // Hidden: one flight for the first team, so that the next steps have something to show on the task
    await startHidden();
    await page.getByRole("link", { name: TASK, exact: true }).click();
    await page.getByText("Contestants (0)").waitFor();
    await page.getByRole("button", { name: "Quick Add" }).click();
    await page.getByLabel("Team").locator("option", { hasText: PILOT_NAME }).waitFor({ state: "attached" });
    const teams = await page.getByLabel("Team").locator("option").allTextContents();
    const mine = await page.getByLabel("Team").locator("option").nth(teams.findIndex((text) => text.includes(PILOT_NAME))).getAttribute("value");
    await page.getByLabel("Team").selectOption({ value: mine! });
    await page.getByLabel("Time at starting point").fill(`${day(0)}T09:00`);
    await page.getByRole("button", { name: "Create", exact: true }).click();
    await page.getByText("Contestants (1)").waitFor();
    await loadContest(contestId);
    await endHidden();
    await narrate("The pencil {edits a team}: its aircraft, airspeed or tracking.", async () => {
      await teamRow(PILOT_NAME).getByRole("button", { name: "Edit team" }).click();
      await page.getByRole("heading", { name: "Edit team registration" }).waitFor();
    });
    await narrate("Change {the airspeed}.", async () => {
      await modal().getByLabel("Airspeed (knots)").fill("95");
    });
    await narrate("And press {Save changes}.", async () => {
      await modal().getByRole("button", { name: "Save changes" }).click();
      await page.getByRole("heading", { name: "Edit team registration" }).waitFor({ state: "hidden" });
    });
    await narrate("The red cross {removes a team}.", async () => {
      await teamRow(REMOVED_NAME).getByRole("button", { name: "Remove team" }).click();
      await page.getByText(REMOVED_NAME).waitFor({ state: "hidden" });
    });
    await say("Only somebody with the delete level can do that. A pilot withdraws their own team, unless a flight is still ahead.", { aside: true });
    await startHidden();
    await page.getByRole("link", { name: TASK, exact: true }).click();
    await page.getByText("Contestants (1)").waitFor();
    await page.waitForTimeout(800);
    await endHidden();
    await narrate("A flight the team already has on a task keeps {its own airspeed}. Only flights added later start from the new one.", async () => {
      await highlight(page.locator("tbody tr").filter({ hasText: PILOT_NAME }).locator("td").nth(5), { durationMs: 3500 });
    });

    // ── Phase: From teams to a task ──
    await chapter("From teams to a task");
    await narrate("This is where a team becomes a contestant. {Quick Add} offers the teams of the contest.", async () => {
      await page.getByRole("button", { name: "Quick Add" }).click();
      await page.getByLabel("Team").waitFor();
      await highlight(page.getByLabel("Team"), { durationMs: 3000 });
    });
    await say("One team on one task is one flight, with its own start time. Placing many teams at once is the scheduling tool, in the next video.", { aside: true });
  },
});
